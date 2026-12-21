"""Digitalización de rellenos raster/vectoriales para máquinas Brother PES.

Pipeline con tres niveles de calidad (el primero disponible se usa):
  1. vtracer  → vectoriza la imagen a polígonos SVG antes de generar puntadas.
               Círculos y contornos salen perfectamente suaves.
  2. scikit-image → find_contours() ordenado; fallback si no hay vtracer.
  3. cv2      → findContours(); requiere opencv-python.
  4. angle-sort → siempre disponible, bueno para formas convexas.
"""
from __future__ import annotations

import io
import math
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, UnidentifiedImageError

try:
    import pyembroidery
except ImportError:
    pyembroidery = None

try:
    import cv2 as _cv2
    _HAS_CV2 = True
except ImportError:
    _cv2 = None
    _HAS_CV2 = False

try:
    from skimage.measure import find_contours as _ski_contours
    _HAS_SKIMAGE = True
except ImportError:
    _ski_contours = None
    _HAS_SKIMAGE = False

try:
    import vtracer as _vtracer
    _HAS_VTRACER = True
except ImportError:
    _vtracer = None
    _HAS_VTRACER = False


MAX_IMAGE_BYTES  = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_STITCHES     = 180_000
PIXELS_PER_MM    = 4
STITCH_LENGTH_MM = 2.5
HOOP_MARGIN_MM   = 5.0
_OUTLINE_RATIO   = 0.30     # fill/bbox ratio below this → tratar como outline
_STITCH_PES      = round(STITCH_LENGTH_MM * 10)   # largo de puntada en PES units
_JUMP_THRESH_SQ  = 50 * 50                         # (PES units)² para decidir TRIM


# ---------------------------------------------------------------------------
# Lectura de imagen
# ---------------------------------------------------------------------------

def _read_image(image_bytes: bytes) -> Image.Image:
    if not image_bytes:
        raise ValueError("El archivo está vacío. Sube una imagen PNG, JPG o WEBP.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("La imagen supera el límite de 12 MB.")
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError(
                    "La imagen es demasiado grande. Reduce su resolución y vuelve a subirla."
                )
            return source.convert("RGBA")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(
            "No se pudo leer la imagen. Usa un archivo PNG, JPG o WEBP válido."
        ) from exc


# ---------------------------------------------------------------------------
# Cuantización raster (fallback cuando vtracer no está disponible)
# ---------------------------------------------------------------------------

def _quantize_design(
    image: Image.Image,
    design_width_mm: float,
    max_colors: int,
    remove_light_background: bool,
) -> Tuple[np.ndarray, np.ndarray, List[Tuple[int, Tuple[int, int, int]]], float, float, np.ndarray]:
    src_w, src_h = image.size
    design_height_mm = design_width_mm * src_h / src_w
    out_w = max(1, round(design_width_mm * PIXELS_PER_MM))
    out_h = max(1, round(design_height_mm * PIXELS_PER_MM))
    resized = image.resize((out_w, out_h), Image.Resampling.LANCZOS)
    rgba = np.asarray(resized, dtype=np.uint8)
    opaque = rgba[:, :, 3] > 16

    if remove_light_background:
        light = np.all(rgba[:, :, :3] >= 235, axis=2) & opaque
        bgmap = Image.fromarray(light.astype(np.uint8) * 255).copy()
        bw, bh = bgmap.size
        edge = ([(x, 0) for x in range(bw)] + [(x, bh-1) for x in range(bw)]
                + [(0, y) for y in range(bh)] + [(bw-1, y) for y in range(bh)])
        for pt in edge:
            if bgmap.getpixel(pt):
                ImageDraw.floodfill(bgmap, pt, 0)
        connected = np.asarray(bgmap, dtype=np.uint8) == 0
        opaque &= ~(light & connected)

    rgb_img = Image.fromarray(rgba[:, :, :3], mode="RGB")
    quantized = rgb_img.quantize(
        colors=min(256, max_colors + int(remove_light_background)),
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE,
    )
    color_idx = np.asarray(quantized, dtype=np.uint8)
    used_idx, counts = np.unique(color_idx[opaque], return_counts=True)
    if not len(used_idx):
        raise ValueError(
            "No se encontró un motivo visible. Desactiva «Eliminar fondo claro» "
            "si tu diseño es blanco o muy claro."
        )
    palette = quantized.getpalette()
    ordered = sorted(zip(used_idx.tolist(), counts.tolist()), key=lambda x: x[1], reverse=True)
    color_rows = [(idx, tuple(palette[idx*3: idx*3+3])) for idx, _ in ordered]
    preview = np.asarray(quantized.convert("RGB"), dtype=np.uint8).copy()
    preview[~opaque] = 255
    return color_idx, opaque, color_rows, design_width_mm, design_height_mm, preview


# ---------------------------------------------------------------------------
# Conversión de unidades  (píxeles ↔ PES units = décimas de mm)
# ---------------------------------------------------------------------------

def _px_to_pes(px: int) -> int:
    return round(px * 10 / PIXELS_PER_MM)

def _pes_to_px(pes: int) -> int:
    return round(pes * PIXELS_PER_MM / 10)


# ---------------------------------------------------------------------------
# Detección de outline/contorno en máscaras raster
# ---------------------------------------------------------------------------

def _region_is_thin_outline(mask: np.ndarray) -> bool:
    rows, cols = np.where(mask)
    if not len(rows):
        return False
    bbox = (int(rows.max())-int(rows.min())+1) * (int(cols.max())-int(cols.min())+1)
    return float(mask.sum()) / max(1, bbox) < _OUTLINE_RATIO


# ---------------------------------------------------------------------------
# Trazado de contornos en máscaras raster (varios métodos, mejor primero)
# ---------------------------------------------------------------------------

def _contour_pts_cv2(mask: np.ndarray, stride: int) -> List[Tuple[int, int]]:
    u8 = mask.astype(np.uint8) * 255
    cnts, _ = _cv2.findContours(u8, _cv2.RETR_EXTERNAL, _cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return []
    pts = max(cnts, key=_cv2.contourArea)[:, 0, :]
    n = len(pts)
    idx = list(range(0, n, stride))
    if idx[-1] != n-1:
        idx.append(n-1)
    result = [(int(pts[i, 0]), int(pts[i, 1])) for i in idx]
    if len(result) > 1:
        result.append(result[0])
    return result


def _contour_pts_skimage(mask: np.ndarray, stride: int) -> List[Tuple[int, int]]:
    """scikit-image find_contours: contorno ordenado sin necesitar OpenCV."""
    cnts = _ski_contours(mask.astype(float), level=0.5)
    if not cnts:
        return []
    pts = max(cnts, key=len)   # shape (N, 2) → (row=y, col=x)
    n = len(pts)
    idx = list(range(0, n, stride))
    if idx[-1] != n-1:
        idx.append(n-1)
    result = [(int(pts[i, 1]), int(pts[i, 0])) for i in idx]   # (col, row) = (x, y)
    if len(result) > 1:
        result.append(result[0])
    return result


def _contour_pts_angular(mask: np.ndarray, stride: int) -> List[Tuple[int, int]]:
    """Fallback universal: ordena por ángulo desde el centroide (bueno para formas convexas)."""
    ys, xs = np.where(mask)
    if not len(ys):
        return []
    cx, cy = float(xs.mean()), float(ys.mean())
    order = np.argsort(np.arctan2(ys.astype(float)-cy, xs.astype(float)-cx))
    xs_s, ys_s = xs[order], ys[order]
    n = len(xs_s)
    idx = list(range(0, n, stride))
    if idx[-1] != n-1:
        idx.append(n-1)
    result = [(int(xs_s[i]), int(ys_s[i])) for i in idx]
    if len(result) > 1:
        result.append(result[0])
    return result


def _get_contour_points(mask: np.ndarray, stride: int) -> List[Tuple[int, int]]:
    """cv2 → skimage → angle-sort: usa el mejor método disponible."""
    if _HAS_CV2:
        pts = _contour_pts_cv2(mask, stride)
        if pts:
            return pts
    if _HAS_SKIMAGE:
        pts = _contour_pts_skimage(mask, stride)
        if pts:
            return pts
    return _contour_pts_angular(mask, stride)


# ---------------------------------------------------------------------------
# Geometría de polígonos (para el pipeline vtracer)
# ---------------------------------------------------------------------------

def _polygon_area(pts: List[Tuple[float, float]]) -> float:
    """Área del polígono (fórmula de Shoelace)."""
    n = len(pts)
    s = sum(pts[i][0]*pts[(i+1)%n][1] - pts[(i+1)%n][0]*pts[i][1] for i in range(n))
    return abs(s) / 2.0


def _polygon_is_thin(pts_pes: List[Tuple[int, int]]) -> bool:
    """True si el polígono ocupa < 30 % de su bounding-box → tratar como outline."""
    if len(pts_pes) < 3:
        return False
    xs = [p[0] for p in pts_pes]
    ys = [p[1] for p in pts_pes]
    bbox = max(1.0, (max(xs)-min(xs)) * (max(ys)-min(ys)))
    return _polygon_area(pts_pes) / bbox < _OUTLINE_RATIO


def _sample_polygon(pts: List[Tuple[int, int]], stitch_len: int) -> List[Tuple[int, int]]:
    """
    Muestrea el polígono cada stitch_len unidades PES usando longitud de arco real.
    Produce puntadas uniformemente espaciadas; funciona con cualquier forma.
    """
    if len(pts) < 2:
        return list(pts)
    result = [pts[0]]
    carried = 0.0
    for i in range(1, len(pts)):
        x0, y0 = pts[i-1]
        x1, y1 = pts[i]
        seg = math.hypot(x1-x0, y1-y0)
        if seg < 1e-9:
            continue
        pos = stitch_len - carried
        while pos <= seg:
            t = pos / seg
            result.append((round(x0 + (x1-x0)*t), round(y0 + (y1-y0)*t)))
            pos += stitch_len
        carried = seg - (pos - stitch_len)
    return result


def _polygon_to_mask(
    pts_pes: List[Tuple[int, int]],
    width_px: int,
    height_px: int,
) -> np.ndarray:
    """Rasteriza un polígono (coordenadas PES) a una máscara booleana (píxeles)."""
    pts_px = [(_pes_to_px(x), _pes_to_px(y)) for x, y in pts_pes]
    img = Image.new("L", (width_px, height_px), 0)
    if len(pts_px) >= 3:
        ImageDraw.Draw(img).polygon(pts_px, fill=255)
    return np.asarray(img, dtype=bool)


# ---------------------------------------------------------------------------
# Vectorización vtracer → polígonos por color
# ---------------------------------------------------------------------------

def _parse_svg_polygon_paths(d: str) -> List[List[Tuple[float, float]]]:
    """Parsea el atributo d de SVG en modo polígono.

    Soporta M/L/Z (absolutos) y m/l/z (relativos).
    vtracer 1.0.0 emite M absoluto + l relativos, p. ej.: M92,28l17,0l-4,17...
    """
    sub_paths: List[List[Tuple[float, float]]] = []
    current: List[Tuple[float, float]] = []
    toks = re.findall(r'[MmLlZz]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?', d)
    cur_x = cur_y = 0.0
    i = 0
    while i < len(toks):
        t = toks[i]; i += 1
        if t in ('M', 'm'):
            if current:
                sub_paths.append(current)
            current = []
            if i + 1 < len(toks):
                dx, dy = float(toks[i]), float(toks[i+1]); i += 2
                if t == 'M':
                    cur_x, cur_y = dx, dy
                else:
                    cur_x += dx; cur_y += dy
                current.append((cur_x, cur_y))
        elif t in ('L', 'l'):
            if i + 1 < len(toks):
                dx, dy = float(toks[i]), float(toks[i+1]); i += 2
                if t == 'L':
                    cur_x, cur_y = dx, dy
                else:
                    cur_x += dx; cur_y += dy
                current.append((cur_x, cur_y))
        elif t in ('Z', 'z'):
            if current:
                current.append(current[0])      # cerrar el bucle
                sub_paths.append(current)
                if current:
                    cur_x, cur_y = current[0]   # reset posición al inicio del sub-path
                current = []
    if current:
        sub_paths.append(current)
    return sub_paths


_ColorGroup = Dict[str, Any]   # {"color": (r,g,b), "paths": [[(pes_x,pes_y),...]]}


def _vectorize_image(
    image: Image.Image,
    design_width_mm: float,
    max_colors: int,
    remove_light_background: bool,
) -> Optional[Tuple[List[_ColorGroup], int, int, float, float]]:
    """
    Convierte la imagen a polígonos ordenados por color usando vtracer.

    Retorna (color_groups, img_w_px, img_h_px, actual_width_mm, actual_height_mm)
    o None si vtracer no está disponible o no produce resultados válidos.

    Los polígonos de cada grupo ya están en unidades PES (décimas de mm) y en
    orden de recorrido continuo → ideal para bordar círculos y contornos.
    """
    if not _HAS_VTRACER:
        return None

    src_w, src_h = image.size
    actual_height_mm = design_width_mm * src_h / src_w
    w_px = max(1, round(design_width_mm * PIXELS_PER_MM))
    h_px = max(1, round(actual_height_mm * PIXELS_PER_MM))

    resized = image.resize((w_px, h_px), Image.Resampling.LANCZOS).convert("RGB")
    buf = io.BytesIO()
    resized.save(buf, format="PNG")

    # vtracer 1.0.0 usa Config + convert_bytes (API distinta de versiones anteriores)
    try:
        cfg = _vtracer.Config(
            mode="polygon",        # M/L/Z → fácil de parsear, suficiente para bordado
            hierarchical="stacked",
            filter_speckle=4,
            color_precision=6,
            layer_difference=16,
            corner_threshold=60,
            length_threshold=4.0,
            max_iterations=10,
            splice_threshold=45,
            path_precision=3,
            max_colors=max_colors,
        )
        svg_str = cfg.convert_bytes(buf.getvalue())
    except Exception:
        return None

    try:
        root = ET.fromstring(svg_str)
    except ET.ParseError:
        return None

    # vtracer 1.0.0: dimensiones como atributos width/height (no viewBox)
    svg_w = float(root.get("width", w_px))
    svg_h = float(root.get("height", h_px))
    # Si el SVG tiene dimensiones distintas a la imagen redimensionada, ajustar escala
    scale_x = w_px / max(1.0, svg_w)
    scale_y = h_px / max(1.0, svg_h)

    colors_map: Dict[Tuple[int,int,int], List[List[Tuple[int,int]]]] = {}
    color_areas: Dict[Tuple[int,int,int], float] = {}

    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        if tag != "path":
            continue
        raw = (elem.get("fill", "") + " " + elem.get("style", "")).lower()
        # vtracer 1.0.0 emite fill="#RRGGBB"
        m2 = re.search(r'#([0-9a-f]{6})', raw)
        if m2:
            h = m2.group(1)
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        else:
            m = re.search(r'rgb\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)', raw)
            if not m:
                continue
            r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))

        if remove_light_background and r >= 235 and g >= 235 and b >= 235:
            continue

        for sub in _parse_svg_polygon_paths(elem.get("d", "")):
            if len(sub) < 3:
                continue
            # Aplicar escala si el SVG no coincide exactamente con la imagen
            pts = [
                (_px_to_pes(round(x * scale_x)), _px_to_pes(round(y * scale_y)))
                for x, y in sub
            ]
            color = (r, g, b)
            colors_map.setdefault(color, []).append(pts)
            color_areas[color] = color_areas.get(color, 0.0) + _polygon_area(pts)

    if not colors_map:
        return None

    sorted_colors = sorted(color_areas, key=lambda c: color_areas[c], reverse=True)
    groups: List[_ColorGroup] = [
        {"color": c, "paths": colors_map[c]}
        for c in sorted_colors[:max_colors]
    ]
    return groups, w_px, h_px, design_width_mm, actual_height_mm


# ---------------------------------------------------------------------------
# Relleno raster boustrophedon (compartido por ambos pipelines)
# ---------------------------------------------------------------------------

def _sample_rows_for_fill(mask: np.ndarray, row_stride: int) -> List[int]:
    sampled = set(range(0, mask.shape[0], row_stride))
    active = np.flatnonzero(mask.any(axis=1))
    if active.size:
        breaks = np.flatnonzero(np.diff(active) > 1) + 1
        for grp in np.split(active, breaks):
            mid = int((int(grp[0]) + int(grp[-1])) // 2)
            if not any(int(grp[0]) <= r <= int(grp[-1]) for r in sampled):
                sampled.add(mid)
    return sorted(sampled)


def _jump_crosses_gap(
    mask: np.ndarray,
    prev: Tuple[int, int],
    tgt: Tuple[int, int],
) -> bool:
    """True si un salto horizontal cruzaría píxeles no cosidos (indica que se debe TRIM)."""
    px0, py0 = _pes_to_px(prev[0]), _pes_to_px(prev[1])
    px1, py1 = _pes_to_px(tgt[0]),  _pes_to_px(tgt[1])
    if py0 != py1 or not 0 <= py0 < mask.shape[0]:
        return False
    l, r = sorted((px0, px1))
    if r - l <= 1:
        return False
    return not bool(mask[py0, l:r+1].all())


# ---------------------------------------------------------------------------
# Primitivas de emisión de puntadas (compartidas por ambos pipelines)
# ---------------------------------------------------------------------------

def _emit_contour(
    pattern: Any,
    pts_pes: List[Tuple[int, int]],
    ci: int, last_pos: Optional[Tuple[int, int]],
    sc: int, tc: int,
    cs: List[int], tm: List[float], ct: List[int],
) -> Tuple[Optional[Tuple[int, int]], int, int]:
    """Emite puntadas a lo largo de una secuencia ordenada de puntos (outline/contorno)."""
    for i, tgt in enumerate(pts_pes):
        if i == 0:
            if last_pos is not None:
                dx, dy = tgt[0]-last_pos[0], tgt[1]-last_pos[1]
                if dx*dx + dy*dy > _JUMP_THRESH_SQ:
                    pattern.trim(); tc += 1; ct[ci] += 1
            pattern.add_stitch_absolute(pyembroidery.JUMP, *tgt)
        else:
            pattern.add_stitch_absolute(pyembroidery.STITCH, *tgt)
            sc += 1; cs[ci] += 1
            if last_pos:
                tm[ci] += math.hypot(tgt[0]-last_pos[0], tgt[1]-last_pos[1]) / 10
            if sc > MAX_STITCHES:
                raise ValueError("El diseño genera demasiadas puntadas. Reduce el tamaño.")
        last_pos = tgt
    return last_pos, sc, tc


def _emit_fill(
    pattern: Any,
    mask: np.ndarray,
    row_stride: int, stitch_stride: int,
    ci: int, last_pos: Optional[Tuple[int, int]],
    sc: int, tc: int,
    cs: List[int], tm: List[float], ct: List[int],
) -> Tuple[Optional[Tuple[int, int]], int, int]:
    """Relleno boustrophedon (scanline en zigzag) para un área sólida."""
    for rn, y in enumerate(_sample_rows_for_fill(mask, row_stride)):
        row = mask[y]
        changes = np.diff(np.pad(row.astype(np.int8), (1, 1)))
        spans = list(zip(
            np.flatnonzero(changes == 1).tolist(),
            (np.flatnonzero(changes == -1) - 1).tolist(),
        ))
        reverse = rn % 2 == 1
        if reverse:
            spans.reverse()

        for start, end in spans:
            xs = list(range(start, end+1, stitch_stride))
            if not xs or xs[-1] != end:
                xs.append(end)
            if start == end:
                xs = [max(0, start-1), min(mask.shape[1]-1, end+1)]
            if reverse:
                xs.reverse()

            for pn, x in enumerate(xs):
                tgt = (_px_to_pes(x), _px_to_pes(y))
                if pn == 0:
                    if last_pos is not None:
                        dx, dy = tgt[0]-last_pos[0], tgt[1]-last_pos[1]
                        if dx*dx+dy*dy > _JUMP_THRESH_SQ or _jump_crosses_gap(mask, last_pos, tgt):
                            pattern.trim(); tc += 1; ct[ci] += 1
                    pattern.add_stitch_absolute(pyembroidery.JUMP, *tgt)
                else:
                    pattern.add_stitch_absolute(pyembroidery.STITCH, *tgt)
                    sc += 1; cs[ci] += 1
                    if last_pos:
                        tm[ci] += math.hypot(tgt[0]-last_pos[0], tgt[1]-last_pos[1]) / 10
                    if sc > MAX_STITCHES:
                        raise ValueError("El diseño genera demasiadas puntadas. Reduce el tamaño.")
                last_pos = tgt
    return last_pos, sc, tc


# ---------------------------------------------------------------------------
# Detección de formas circulares/elípticas
# ---------------------------------------------------------------------------

def _is_circular_shape(mask: np.ndarray) -> bool:
    """True si la máscara es aproximadamente un círculo o elipse."""
    rows, cols = np.where(mask)
    if not len(rows):
        return False
    bbox_h = int(rows.max()) - int(rows.min()) + 1
    bbox_w = int(cols.max()) - int(cols.min()) + 1
    # Relación de aspecto (1 = cuadrado, bueno para círculos)
    aspect = min(bbox_h, bbox_w) / max(1.0, max(bbox_h, bbox_w))
    if aspect < 0.70:
        return False  # demasiado alargado para ser un círculo
    # Un círculo ocupa π/4 ≈ 0.785 de su bounding-box
    fill = float(mask.sum()) / max(1, bbox_h * bbox_w)
    return 0.55 <= fill <= 0.95


# ---------------------------------------------------------------------------
# Relleno concéntrico para círculos y elipses
# ---------------------------------------------------------------------------

def _emit_concentric_fill(
    pattern: Any,
    mask: np.ndarray,
    row_stride: int,
    stitch_stride: int,
    ci: int,
    last_pos: Optional[Tuple[int, int]],
    sc: int, tc: int,
    cs: List[int], tm: List[float], ct: List[int],
) -> Tuple[Optional[Tuple[int, int]], int, int]:
    """
    Rellena formas circulares/elípticas con puntadas concéntricas.
    Genera anillos desde el borde exterior hacia el centro, alternando
    el sentido (horario / antihorario) para mínimos saltos de hilo.
    """
    rows, cols = np.where(mask)
    if not len(rows):
        return last_pos, sc, tc

    cy = (float(rows.min()) + float(rows.max())) / 2.0
    cx = (float(cols.min()) + float(cols.max())) / 2.0
    max_r = float(np.sqrt(((rows.astype(float) - cy) ** 2 +
                           (cols.astype(float) - cx) ** 2)).max())

    r = max_r
    ring_idx = 0

    while r >= 0:
        if r < 0.5:
            # Punto central
            ipx, ipy = round(cx), round(cy)
            if 0 <= ipy < mask.shape[0] and 0 <= ipx < mask.shape[1] and mask[ipy, ipx]:
                tgt = (_px_to_pes(ipx), _px_to_pes(ipy))
                if last_pos is not None:
                    dx, dy = tgt[0] - last_pos[0], tgt[1] - last_pos[1]
                    if dx * dx + dy * dy > _JUMP_THRESH_SQ:
                        pattern.trim(); tc += 1; ct[ci] += 1
                pattern.add_stitch_absolute(pyembroidery.JUMP, *tgt)
                pattern.add_stitch_absolute(pyembroidery.STITCH, *tgt)
                sc += 1; cs[ci] += 1
                if last_pos:
                    tm[ci] += math.hypot(tgt[0] - last_pos[0], tgt[1] - last_pos[1]) / 10
                last_pos = tgt
                if sc > MAX_STITCHES:
                    raise ValueError("El diseño genera demasiadas puntadas. Reduce el tamaño.")
            break

        circ_px = 2.0 * math.pi * r
        n_pts = max(4, round(circ_px / max(1, stitch_stride)))
        # Alternar sentido del recorrido (antihorario / horario)
        start_angle = 0.0 if ring_idx % 2 == 0 else math.pi
        direction = 1 if ring_idx % 2 == 0 else -1

        pts_px = []
        for i in range(n_pts):
            angle = start_angle + direction * 2.0 * math.pi * i / n_pts
            px = cx + r * math.cos(angle)
            py = cy + r * math.sin(angle)
            ipx, ipy = round(px), round(py)
            if 0 <= ipy < mask.shape[0] and 0 <= ipx < mask.shape[1] and mask[ipy, ipx]:
                pts_px.append((ipx, ipy))

        if pts_px:
            pts_px.append(pts_px[0])  # cerrar el anillo
            pts_pes = [(_px_to_pes(x), _px_to_pes(y)) for x, y in pts_px]
            last_pos, sc, tc = _emit_contour(
                pattern, pts_pes, ci, last_pos, sc, tc, cs, tm, ct
            )

        r -= row_stride
        ring_idx += 1

    return last_pos, sc, tc


# ---------------------------------------------------------------------------
# Renderizado visual de puntadas reales
# ---------------------------------------------------------------------------

def _generate_stitch_preview_png(
    pattern: Any,
    palette_colors: List[Tuple[int, int, int]],
    max_px: int = 900,
) -> Optional[bytes]:
    """Dibuja las puntadas reales del patrón sobre fondo blanco y retorna PNG.

    Cada par de puntos STITCH consecutivos genera una línea coloreada, igual
    a como los verá la máquina. Los saltos (JUMP) no se dibujan para que solo
    se vean los hilos bordados, no los recorridos de posicionamiento.
    """
    if pyembroidery is None or not getattr(pattern, "stitches", None):
        return None

    # Límites del área de puntadas
    xs = [int(s[0]) for s in pattern.stitches]
    ys = [int(s[1]) for s in pattern.stitches]
    if not xs:
        return None

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    range_x = max(1, max_x - min_x)
    range_y = max(1, max_y - min_y)

    if range_x >= range_y:
        pw = max_px
        ph = max(80, round(max_px * range_y / range_x))
    else:
        ph = max_px
        pw = max(80, round(max_px * range_x / range_y))

    margin = 16
    dw = max(1, pw - 2 * margin)
    dh = max(1, ph - 2 * margin)

    def tx(v: float) -> int:
        return margin + round((v - min_x) / range_x * dw)

    def ty(v: float) -> int:
        return margin + round((v - min_y) / range_y * dh)

    img = Image.new("RGB", (pw, ph), (250, 250, 250))
    draw_ctx = ImageDraw.Draw(img)

    color_idx = 0
    current_seg: List[Tuple[int, int]] = []

    def _flush() -> None:
        if len(current_seg) >= 2:
            ci = min(color_idx, len(palette_colors) - 1)
            r, g, b = palette_colors[ci]
            draw_ctx.line(current_seg, fill=(r, g, b), width=2)

    for s in pattern.stitches:
        x, y, cmd = int(s[0]), int(s[1]), int(s[2])
        if cmd == pyembroidery.STITCH:
            current_seg.append((tx(x), ty(y)))
        elif cmd == pyembroidery.JUMP:
            # Fin del segmento anterior; el JUMP es el nuevo punto de arranque
            _flush()
            current_seg = [(tx(x), ty(y))]
        elif cmd == pyembroidery.COLOR_CHANGE:
            _flush()
            color_idx = min(color_idx + 1, len(palette_colors) - 1)
            current_seg = []
        elif cmd == pyembroidery.END:
            _flush()
            break
        else:
            # TRIM u otro comando → rompe la cadena
            _flush()
            current_seg = []

    _flush()

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _extract_animation_data(
    pattern: Any,
    palette_colors: List[Tuple[int, int, int]],
    max_pts: int = 120_000,
) -> Optional[Dict[str, Any]]:
    """Extrae coords de puntadas para animación JS en el navegador.

    Devuelve None si no hay datos. Los puntos se normalizan a 0-1000 en cada
    eje; el aspect ratio real se devuelve por separado para que el canvas JS
    tenga las proporciones correctas.
    """
    if pyembroidery is None or not getattr(pattern, "stitches", None):
        return None
    raw = pattern.stitches
    if not raw:
        return None

    all_x = [int(s[0]) for s in raw]
    all_y = [int(s[1]) for s in raw]
    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    rx = max(1, max_x - min_x)
    ry = max(1, max_y - min_y)

    CMD_STITCH = 0
    CMD_JUMP   = 1
    CMD_COLOR  = 2

    pts: List[List[int]] = []
    for s in raw:
        x, y, cmd = int(s[0]), int(s[1]), int(s[2])
        nx = round((x - min_x) / rx * 1000)
        ny = round((y - min_y) / ry * 1000)
        if cmd == pyembroidery.STITCH:
            pts.append([nx, ny, CMD_STITCH])
        elif cmd == pyembroidery.JUMP:
            pts.append([nx, ny, CMD_JUMP])
        elif cmd == pyembroidery.COLOR_CHANGE:
            pts.append([0, 0, CMD_COLOR])
        elif cmd == pyembroidery.END:
            break

    # Si hay demasiados puntos, submuestrear preservando cambios de color
    if len(pts) > max_pts:
        step = len(pts) / max_pts
        sampled: List[List[int]] = []
        for i, p in enumerate(pts):
            if p[2] == CMD_COLOR or round(i / step) != round((i - 1) / step):
                sampled.append(p)
        pts = sampled

    return {
        "pts":    pts,
        "colors": ["#{:02X}{:02X}{:02X}".format(*c) for c in palette_colors],
        "aspect": rx / ry,
    }


# ---------------------------------------------------------------------------
# Función principal
# ---------------------------------------------------------------------------

def digitize_image_to_pes(
    image_bytes: bytes,
    hoop_width_mm: float,
    hoop_height_mm: float,
    design_width_mm: float,
    max_colors: int = 8,
    row_spacing_mm: float = 0.5,
    remove_light_background: bool = True,
    pes_version: int = 6,
) -> Dict[str, Any]:
    """Convierte una imagen raster en un archivo de bordado Brother PES.

    Si vtracer está instalado vectoriza la imagen primero (mejor calidad en
    círculos y contornos); de lo contrario usa cuantización raster con trazado
    de contornos vía scikit-image, cv2 o angle-sort según disponibilidad.
    La firma de la función es idéntica a la versión anterior.
    """
    if pyembroidery is None:
        raise ValueError(
            "Falta la dependencia pyembroidery. Instala los paquetes de requirements.txt "
            "y reinicia la aplicación."
        )

    for label, value in (
        ("ancho del bastidor", hoop_width_mm),
        ("alto del bastidor", hoop_height_mm),
        ("ancho del diseño", design_width_mm),
        ("separación de puntadas", row_spacing_mm),
    ):
        if not np.isfinite(value):
            raise ValueError(f"El {label} debe ser un número válido.")
    if hoop_width_mm <= 0 or hoop_height_mm <= 0:
        raise ValueError("Las dimensiones del bastidor deben ser mayores que cero.")
    if design_width_mm < 10:
        raise ValueError("El diseño debe tener al menos 10 mm de ancho.")
    if design_width_mm > hoop_width_mm - 2 * HOOP_MARGIN_MM:
        raise ValueError(
            "El diseño no cabe en el ancho del bastidor con un margen de seguridad de 5 mm."
        )
    if not 1 <= max_colors <= 12:
        raise ValueError("El diseño debe usar entre 1 y 12 colores.")
    if not 0.5 <= row_spacing_mm <= 1.0:
        raise ValueError("La separación entre filas debe estar entre 0,5 y 1 mm.")
    if pes_version not in (1, 6):
        raise ValueError("La versión PES debe ser 1 o 6.")

    image = _read_image(image_bytes)
    row_stride    = max(2, round(row_spacing_mm * PIXELS_PER_MM))
    stitch_stride = max(1, round(STITCH_LENGTH_MM * PIXELS_PER_MM))

    # ---- Intentar pipeline vectorial (vtracer) ----------------------------
    vec = _vectorize_image(image, design_width_mm, max_colors, remove_light_background)

    if vec is not None:
        color_groups, img_w_px, img_h_px, actual_width_mm, actual_height_mm = vec
        palette_colors = [cg["color"] for cg in color_groups]
        preview_rgb = np.asarray(
            image.resize((img_w_px, img_h_px), Image.Resampling.LANCZOS).convert("RGB"),
            dtype=np.uint8,
        )
        raster_data = None
        stitch_type = "Vectorial (vtracer) · contorno continuo + relleno"
    else:
        # ---- Fallback: cuantización raster -----------------------------------
        raster_data = _quantize_design(image, design_width_mm, max_colors, remove_light_background)
        color_idx, opaque, colors, actual_width_mm, actual_height_mm, preview_rgb = raster_data
        img_h_px, img_w_px = color_idx.shape
        palette_colors = [c for _, c in colors]
        color_groups = None
        stitch_type = "Raster · contorno continuo + relleno por filas"

    if actual_height_mm > hoop_height_mm - 2 * HOOP_MARGIN_MM:
        raise ValueError(
            f"El diseño mide aprox. {actual_height_mm:.1f} mm de alto "
            "y no cabe en el bastidor con margen. Reduce su ancho."
        )

    n = len(palette_colors)
    pattern = pyembroidery.EmbPattern()
    pattern["name"] = "Costuras Loreto"

    # Pre-registrar todos los hilos antes de generar puntadas
    for ci, (r, g, b) in enumerate(palette_colors):
        thread = pyembroidery.EmbThread()
        thread.color = (r << 16) | (g << 8) | b
        thread.name = f"Hilo {ci + 1}"
        pattern.add_thread(thread)

    sc = 0;  tc = 0
    cs: List[int]   = [0] * n
    tm: List[float] = [0.0] * n
    ct: List[int]   = [0] * n
    last_pos: Optional[Tuple[int, int]] = None

    for ci, color in enumerate(palette_colors):
        if ci > 0:
            pattern.trim()           # cortar hilo limpiamente
            pattern.color_change()   # señalar cambio a la máquina

        if color_groups is not None:
            # ================================================================
            # Pipeline vtracer: cada color tiene polígonos en PES units,
            # ya ordenados en trayectoria continua.
            # ================================================================
            for poly_pts in color_groups[ci]["paths"]:
                if _polygon_is_thin(poly_pts):
                    # Outline/contorno → recorrer el perímetro directamente
                    sampled = _sample_polygon(poly_pts, _STITCH_PES)
                    last_pos, sc, tc = _emit_contour(
                        pattern, sampled, ci, last_pos, sc, tc, cs, tm, ct
                    )
                else:
                    # Área sólida → rasterizar el polígono y rellenar
                    mask = _polygon_to_mask(poly_pts, img_w_px, img_h_px)
                    if mask.any():
                        if _is_circular_shape(mask):
                            last_pos, sc, tc = _emit_concentric_fill(
                                pattern, mask, row_stride, stitch_stride,
                                ci, last_pos, sc, tc, cs, tm, ct
                            )
                        else:
                            last_pos, sc, tc = _emit_fill(
                                pattern, mask, row_stride, stitch_stride,
                                ci, last_pos, sc, tc, cs, tm, ct
                            )
        else:
            # ================================================================
            # Pipeline raster: máscara de color desde índice de paleta.
            # ================================================================
            palette_index = colors[ci][0]
            mask = (color_idx == palette_index) & opaque
            if _region_is_thin_outline(mask):
                pts_px = _get_contour_points(mask, stitch_stride)
                pts_pes = [(_px_to_pes(x), _px_to_pes(y)) for x, y in pts_px]
                last_pos, sc, tc = _emit_contour(
                    pattern, pts_pes, ci, last_pos, sc, tc, cs, tm, ct
                )
            else:
                if _is_circular_shape(mask):
                    last_pos, sc, tc = _emit_concentric_fill(
                        pattern, mask, row_stride, stitch_stride,
                        ci, last_pos, sc, tc, cs, tm, ct
                    )
                else:
                    last_pos, sc, tc = _emit_fill(
                        pattern, mask, row_stride, stitch_stride,
                        ci, last_pos, sc, tc, cs, tm, ct
                    )

    if sc == 0:
        raise ValueError(
            "No se pudieron generar puntadas. Prueba con un dibujo de formas más grandes."
        )

    pattern.end()   # comando END obligatorio para PES válido

    output = io.BytesIO()
    pyembroidery.write_pes(pattern, output, {"version": pes_version, "pes version": pes_version})

    # Renderizar preview de puntadas reales antes de que el patrón quede en memoria
    stitch_preview_png = _generate_stitch_preview_png(pattern, palette_colors)
    animation_data     = _extract_animation_data(pattern, palette_colors)

    preview_img = Image.fromarray(preview_rgb, mode="RGB")
    prev_buf = io.BytesIO()
    preview_img.save(prev_buf, format="PNG")

    return {
        "file_bytes":         output.getvalue(),
        "stitch_count":       sc,
        "trim_count":         tc,
        "stitch_type":        stitch_type,
        "row_spacing_mm":     row_spacing_mm,
        "stitch_preview_png": stitch_preview_png,
        "thread_steps": [
            {
                "step":              i + 1,
                "color":             "#{:02X}{:02X}{:02X}".format(*palette_colors[i]),
                "stitch_count":      cs[i],
                "thread_length_mm":  round(tm[i], 1),
                "trim_count":        ct[i],
            }
            for i in range(n)
        ],
        "colors":         ["#{:02X}{:02X}{:02X}".format(*c) for c in palette_colors],
        "width_mm":       actual_width_mm,
        "height_mm":      actual_height_mm,
        "pes_version":    pes_version,
        "preview_png":    prev_buf.getvalue(),
        "animation_data": animation_data,
    }
