"""Digitalización de imágenes a bordado Brother PES.

Cómo funciona (v2):
  1. La imagen se reduce a una paleta de hilos y se limpia (sin píxeles
     sueltos ni colores intermedios del antialiasing).
  2. Cada color produce una máscara con SOLO su zona visible. Un anillo
     (p. ej. el borde amarillo de un escudo) es un anillo, no un disco lleno.
  3. Cada zona conectada se borda según su grosor:
       · franja / anillo / letra (hasta 7 mm) → puntada SATÉN: zigzag apretado
                             de lado a lado siguiendo el eje central; los trazos
                             finos salen como cordón (mín. 1 mm de ancho)
       · mancha chica      → relleno paralelo al contorno
       · área grande       → relleno tatami por filas, agrupado por secciones
                             para minimizar cortes, con contorno previo.
  4. Se agregan remates al inicio y fin de cada tramo y un corte (TRIM) antes
     de cada salto que cruce fuera del motivo.
"""
from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, UnidentifiedImageError

try:
    import pyembroidery
except ImportError:
    pyembroidery = None

try:
    from scipy import ndimage as _ndi
except ImportError:  # scipy llega con scikit-image
    _ndi = None

try:
    from skimage.measure import find_contours as _find_contours
    from skimage.morphology import skeletonize as _skeletonize
except ImportError:
    _find_contours = None
    _skeletonize = None


MAX_IMAGE_BYTES  = 12 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_STITCHES     = 180_000
HOOP_MARGIN_MM   = 5.0

RES_PX_PER_MM        = 8      # resolución de trabajo de las máscaras (0,125 mm)
PIXELS_PER_MM        = RES_PX_PER_MM
STITCH_LENGTH_MM     = 2.0    # puntada de contorno / corrida
FILL_STITCH_MM       = 2.0    # puntada del relleno: corta para que no quede suelto
FILL_ANGLE_DEG       = 45     # relleno en diagonal (no se notan las filas)
UNDERLAY_SPACING_MM  = 2.0    # base de refuerzo bajo el relleno
UNDERLAY_STITCH_MM   = 3.0
UNDERLAY_INSET_MM    = 0.3    # la base queda escondida dentro del borde
MAX_STITCH_MM        = 7.0    # nunca dejar una puntada más larga que esto
TRIM_JUMP_MM         = 2.0    # saltos mayores llevan corte de hilo
TRAVEL_MM            = 3.0    # desplazamiento cosido permitido dentro del motivo
LOCK_MM              = 0.4    # largo de las puntadas de remate
PULL_COMP_PX         = 2      # compensación de tirón (≈0,25 mm de solape entre colores)
RUN_MAX_THICK_MM     = 1.0    # más delgado que esto → solo puntada corrida
CONTOUR_MAX_THICK_MM = 8.0    # hasta este grosor → relleno que sigue el contorno
MIN_COLOR_SHARE      = 0.015  # colores con <1,5 % del área se funden con el más parecido
MIN_REGION_MM2       = 0.6    # zonas menores a esto no se bordan
MAX_HOLES_CONTOUR    = 2      # franjas con más huecos (letras dentro) → tatami
SATIN_DENSITY_MM     = 0.18   # avance por puntada (cada lado queda a 0,36 mm)
THREAD_WIDTH_MM      = 0.42   # grosor del hilo en las vistas (40 wt)
SATIN_MIN_LENGTH_MM  = 2.5    # trazos más cortos se rellenan como mancha
SATIN_MIN_WIDTH_MM   = 0.8    # ancho mínimo: trazos finos salen como cordón
SATIN_MAX_WIDTH_MM   = 4.5    # franjas más anchas → relleno (satén largo se suelta)
SATIN_PULL_MM        = 0.1    # ensanche por lado para compensar el tirón del hilo
SATIN_THIN_PX        = 1      # afinado de letras/trazos (1 px = 0,125 mm por lado)
SATIN_OVERLAP_MM     = 2.0    # un satén cerrado (anillo) pasa 2 mm sobre su inicio
SAME_COLOR_DIST      = 48     # distancia RGB bajo la cual dos tonos son el mismo hilo


def _mm_to_pes(v_mm: float) -> int:
    return round(v_mm * 10)


def _px_to_pes(px: float) -> int:
    return round(px * 10 / RES_PX_PER_MM)


def _pes_to_px(pes: float) -> int:
    return round(pes * RES_PX_PER_MM / 10)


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
# Separación de colores: una máscara limpia por hilo
# ---------------------------------------------------------------------------

def _segment_colors(
    image: Image.Image,
    design_width_mm: float,
    max_colors: int,
    remove_light_background: bool,
) -> Tuple[List[Tuple[Tuple[int, int, int], np.ndarray]], float, np.ndarray]:
    """Devuelve [(rgb, máscara)], alto en mm y preview RGB de los colores."""
    src_w, src_h = image.size
    design_height_mm = design_width_mm * src_h / src_w
    out_w = max(1, round(design_width_mm * RES_PX_PER_MM))
    out_h = max(1, round(design_height_mm * RES_PX_PER_MM))
    # Los colores se separan a la resolución original (o reducida si es mayor):
    # ampliar con LANCZOS crearía tonos intermedios que no son hilos reales.
    if src_w > out_w:
        work = image.resize((out_w, out_h), Image.Resampling.LANCZOS)
    else:
        work = image
    rgba = np.asarray(work, dtype=np.uint8)
    opaque = rgba[:, :, 3] > 16

    if remove_light_background:
        light = np.all(rgba[:, :, :3] >= 225, axis=2) & opaque
        labels, _ = _ndi.label(light)
        border = np.unique(np.concatenate([
            labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]
        ]))
        border = border[border > 0]
        opaque &= ~np.isin(labels, border)

    if not opaque.any():
        raise ValueError(
            "No se encontró un motivo visible. Desactiva «Eliminar fondo claro» "
            "si tu diseño es blanco o muy claro."
        )

    # Cuantizar solo los píxeles del motivo (el fondo no gasta colores)
    pix = rgba[:, :, :3][opaque]
    strip = Image.fromarray(pix.reshape(1, -1, 3), mode="RGB")
    q = strip.quantize(colors=max(1, min(256, max_colors)),
                       method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    q_idx = np.asarray(q, dtype=np.uint8).reshape(-1)
    pal = np.array(q.getpalette()[: 256 * 3], dtype=np.int32).reshape(-1, 3)

    used, counts = np.unique(q_idx, return_counts=True)
    total = counts.sum()
    # Fusionar tonos casi iguales (MEDIANCUT parte un mismo rojo en varios)
    keep: List[int] = []
    for u, c in sorted(zip(used.tolist(), counts.tolist()), key=lambda t: -t[1]):
        if c / total < MIN_COLOR_SHARE:
            continue
        if any(((pal[u] - pal[k]) ** 2).sum() < SAME_COLOR_DIST ** 2 for k in keep):
            continue
        keep.append(u)
    if not keep:
        keep = [int(used[np.argmax(counts)])]
    keep_arr = np.array(keep)
    # Colores minoritarios (bordes antialias, ruido JPG) → color conservado más cercano
    dist = ((pal[used][:, None, :] - pal[keep_arr][None, :, :]) ** 2).sum(axis=2)
    remap = {int(u): int(keep_arr[np.argmin(d)]) for u, d in zip(used, dist)}
    q_idx = np.vectorize(remap.get, otypes=[np.uint8])(q_idx)

    BG = 255
    index_img = np.full(opaque.shape, BG, dtype=np.uint8)
    index_img[opaque] = q_idx
    if index_img.shape != (out_h, out_w):
        index_img = np.asarray(
            Image.fromarray(index_img, mode="L").resize((out_w, out_h), Image.Resampling.NEAREST),
            dtype=np.uint8,
        )
    # Filtro de moda: elimina el halo de 1-2 px entre colores y suaviza bordes
    index_img = np.asarray(
        Image.fromarray(index_img, mode="L").filter(ImageFilter.ModeFilter(5)),
        dtype=np.uint8,
    )

    min_px = MIN_REGION_MM2 * RES_PX_PER_MM ** 2
    layers: List[Tuple[Tuple[int, int, int], np.ndarray]] = []
    for idx in keep:
        mask = index_img == idx
        labels, nlab = _ndi.label(mask)
        if nlab:
            sizes = _ndi.sum(mask, labels, range(1, nlab + 1))
            small = np.flatnonzero(sizes < min_px) + 1
            if small.size:
                mask &= ~np.isin(labels, small)
        if mask.any():
            layers.append((tuple(int(v) for v in pal[idx]), mask))

    if not layers:
        raise ValueError(
            "No se encontró un motivo visible. Prueba con una imagen de formas más grandes."
        )

    # Tras la limpieza, un color que quedó casi vacío se suma al más parecido
    total_px = sum(int(m.sum()) for _, m in layers)
    while len(layers) > 1:
        areas = [int(m.sum()) for _, m in layers]
        i = int(np.argmin(areas))
        if areas[i] / total_px >= MIN_COLOR_SHARE:
            break
        rgb_i, m_i = layers.pop(i)
        j = min(range(len(layers)), key=lambda k: sum(
            (a - b) ** 2 for a, b in zip(layers[k][0], rgb_i)))
        layers[j] = (layers[j][0], layers[j][1] | m_i)

    preview = np.full((out_h, out_w, 3), 255, dtype=np.uint8)
    for rgb, mask in layers:
        preview[mask] = rgb
    return layers, design_height_mm, preview


# ---------------------------------------------------------------------------
# Emisor de puntadas con remates, cortes y contadores
# ---------------------------------------------------------------------------

class _Stitcher:
    def __init__(self, pattern: Any, n_colors: int):
        self.p = pattern
        self.pos: Optional[Tuple[int, int]] = None
        self.sc = 0
        self.tc = 0
        self.cs = [0] * n_colors
        self.tm = [0.0] * n_colors
        self.ct = [0] * n_colors
        self.ci = 0
        self._need_tie_in = True
        self._last_dir: Optional[Tuple[float, float]] = None
        self.ox = 0  # origen (px) de la zona recortada que se está bordando
        self.oy = 0

    def pes(self, x_px: float, y_px: float) -> Tuple[int, int]:
        return _px_to_pes(x_px + self.ox), _px_to_pes(y_px + self.oy)

    # -- primitivas ---------------------------------------------------------
    def _raw_stitch(self, x: float, y: float) -> None:
        tgt = (round(x), round(y))
        if self.pos is not None:
            self.tm[self.ci] += math.hypot(tgt[0] - self.pos[0], tgt[1] - self.pos[1]) / 10
        self.p.add_stitch_absolute(pyembroidery.STITCH, *tgt)
        self.sc += 1
        self.cs[self.ci] += 1
        if self.sc > MAX_STITCHES:
            raise ValueError("El diseño genera demasiadas puntadas. Reduce el tamaño.")
        self.pos = tgt

    def _tie_off(self) -> None:
        if self.pos is None or self._last_dir is None:
            return
        ux, uy = self._last_dir
        d = _mm_to_pes(LOCK_MM)
        x, y = self.pos
        for k in (1, 0, 1, 0):
            self._raw_stitch(x - ux * d * k, y - uy * d * k)

    def trim(self) -> None:
        self._tie_off()
        self.p.trim()
        self.tc += 1
        self.ct[self.ci] += 1
        self._need_tie_in = True

    def new_color(self, ci: int) -> None:
        if ci > 0:
            self._tie_off()
            self.p.trim()
            self.p.color_change()
        self.ci = ci
        self._need_tie_in = True
        self._last_dir = None

    def jump(self, tgt: Tuple[int, int]) -> None:
        self.p.add_stitch_absolute(pyembroidery.JUMP, *tgt)
        self.pos = tgt
        self._need_tie_in = True

    def stitch_to(self, tgt: Tuple[int, int]) -> None:
        if self.pos is None:
            self.jump(tgt)
            return
        dx, dy = tgt[0] - self.pos[0], tgt[1] - self.pos[1]
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy = dx / length, dy / length
        if self._need_tie_in:
            d = _mm_to_pes(LOCK_MM)
            x, y = self.pos
            for k in (1, 0, 1, 0):
                self._raw_stitch(x + ux * d * k, y + uy * d * k)
            self._need_tie_in = False
        max_len = _mm_to_pes(MAX_STITCH_MM)
        parts = max(1, math.ceil(length / max_len))
        x0, y0 = self.pos
        for k in range(1, parts + 1):
            self._raw_stitch(x0 + dx * k / parts, y0 + dy * k / parts)
        self._last_dir = (ux, uy)

    def travel_to(self, tgt: Tuple[int, int], inside: bool) -> None:
        """Llega al inicio de un tramo: cose si el camino va por dentro y es corto,
        si no corta el hilo y salta."""
        if self.pos is None:
            self.jump(tgt)
            return
        d = math.hypot(tgt[0] - self.pos[0], tgt[1] - self.pos[1])
        if d < 1:
            return
        if (inside and d <= _mm_to_pes(TRAVEL_MM)) or d <= _mm_to_pes(0.8):
            self.stitch_to(tgt)
            return
        if d > _mm_to_pes(TRIM_JUMP_MM):
            self.trim()
        self.jump(tgt)


def _segment_inside(st: "_Stitcher", mask: np.ndarray, a_pes: Tuple[int, int],
                    b_pes: Tuple[int, int]) -> bool:
    """True si el segmento (unidades PES) va por dentro de la máscara local."""
    ax, ay = a_pes[0] * RES_PX_PER_MM / 10 - st.ox, a_pes[1] * RES_PX_PER_MM / 10 - st.oy
    bx, by = b_pes[0] * RES_PX_PER_MM / 10 - st.ox, b_pes[1] * RES_PX_PER_MM / 10 - st.oy
    n = max(2, int(math.hypot(bx - ax, by - ay)) + 1)
    xs = np.round(np.linspace(ax, bx, n)).astype(int)
    ys = np.round(np.linspace(ay, by, n)).astype(int)
    if xs.min() < 0 or ys.min() < 0 or xs.max() >= mask.shape[1] or ys.max() >= mask.shape[0]:
        return False
    return bool(mask[ys, xs].all())


# ---------------------------------------------------------------------------
# Geometría auxiliar
# ---------------------------------------------------------------------------

def _resample_closed(pts: np.ndarray, step: float) -> np.ndarray:
    """Remuestrea una curva cerrada (N,2) cada `step` unidades de arco."""
    if len(pts) < 3:
        return pts
    if not np.allclose(pts[0], pts[-1]):
        pts = np.vstack([pts, pts[:1]])
    seg = np.hypot(*np.diff(pts, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = cum[-1]
    if total < step:
        return pts
    n = max(3, int(round(total / step)))
    t = np.linspace(0, total, n + 1)
    x = np.interp(t, cum, pts[:, 0])
    y = np.interp(t, cum, pts[:, 1])
    return np.stack([x, y], axis=1)


def _contours_at(field: np.ndarray, level: float) -> List[np.ndarray]:
    """Curvas cerradas (x,y en px) donde `field` = level. field debe tener borde 0."""
    out = []
    for c in _find_contours(field, level):
        if len(c) >= 4:
            out.append(np.stack([c[:, 1], c[:, 0]], axis=1))  # (row,col) → (x,y)
    return out


def _rotate_to_nearest(curve: np.ndarray, pos_px: Optional[Tuple[float, float]]) -> np.ndarray:
    """Empieza la curva cerrada en el punto más cercano a la posición actual."""
    closed = np.allclose(curve[0], curve[-1])
    body = curve[:-1] if closed else curve
    if pos_px is not None and len(body):
        i = int(np.argmin(((body - np.array(pos_px)) ** 2).sum(axis=1)))
        body = np.roll(body, -i, axis=0)
    return np.vstack([body, body[:1]])


# ---------------------------------------------------------------------------
# Tipos de puntada
# ---------------------------------------------------------------------------

def _pos_px(st: _Stitcher) -> Optional[Tuple[float, float]]:
    if st.pos is None:
        return None
    return st.pos[0] * RES_PX_PER_MM / 10 - st.ox, st.pos[1] * RES_PX_PER_MM / 10 - st.oy


def _run_curves(st: _Stitcher, curves: List[np.ndarray], travel_mask: np.ndarray,
                step_px: float) -> None:
    """Borda una lista de curvas cerradas, eligiendo siempre la más cercana."""
    pending = [c for c in curves if len(c) >= 3]
    while pending:
        here = _pos_px(st)
        if here is None:
            k = 0
        else:
            k = int(np.argmin([
                ((c[:-1] - np.array(here)) ** 2).sum(axis=1).min() for c in pending
            ]))
        curve = _rotate_to_nearest(pending.pop(k), here)
        curve = _resample_closed(curve, step_px)
        pts = [st.pes(x, y) for x, y in curve]
        start = pts[0]
        inside = st.pos is not None and _segment_inside(st, travel_mask, st.pos, start)
        st.travel_to(start, inside)
        for p in pts[1:]:
            st.stitch_to(p)


def _emit_running_outline(st: _Stitcher, comp: np.ndarray) -> None:
    padded = np.pad(comp.astype(float), 1)
    curves = [c - 1 for c in _contours_at(padded, 0.5)]
    _run_curves(st, curves, np.ones_like(comp, dtype=bool), STITCH_LENGTH_MM * RES_PX_PER_MM)


def _emit_contour_fill(st: _Stitcher, comp: np.ndarray, spacing_px: float) -> None:
    """Relleno paralelo al contorno: curvas a distancia constante del borde,
    de afuera hacia adentro. En un anillo produce solo círculos dentro del anillo."""
    padded = np.pad(comp, 1)
    dist = _ndi.distance_transform_edt(padded)
    dmax = float(dist.max())
    travel = _ndi.binary_dilation(comp, iterations=1)
    level = min(spacing_px / 2, dmax * 0.5)
    step = STITCH_LENGTH_MM * RES_PX_PER_MM * 0.8
    while level < dmax:
        curves = [c - 1 for c in _contours_at(dist, level)]
        _run_curves(st, curves, travel, step)
        level += spacing_px


def _sample_rows_for_fill(mask: np.ndarray, row_stride: float) -> List[int]:
    """Filas a bordar: cada row_stride px (admite decimales, p. ej. 0,35 mm = 2,8 px)
    y además una fila en cada franja horizontal delgada entre filas regulares."""
    sampled = set(np.round(np.arange(row_stride / 2, mask.shape[0], row_stride)).astype(int).tolist())
    sampled = {r for r in sampled if 0 <= r < mask.shape[0]}
    active = np.flatnonzero(mask.any(axis=1))
    if active.size:
        breaks = np.flatnonzero(np.diff(active) > 1) + 1
        for grp in np.split(active, breaks):
            lo, hi = int(grp[0]), int(grp[-1])
            if not any(lo <= r <= hi for r in sampled):
                sampled.add((lo + hi) // 2)
    return sorted(sampled)


def _rotated_grid(comp: np.ndarray, angle_deg: float):
    """Gira la máscara para rellenar en diagonal. Devuelve (máscara girada,
    función girada→original, función original→girada), coordenadas (x, y) en px."""
    th = math.radians(angle_deg)
    c, s_ = math.cos(th), math.sin(th)
    h, w = comp.shape
    c0 = np.array([(w - 1) / 2, (h - 1) / 2])
    R = np.array([[c, -s_], [s_, c]])
    corners = np.array([[0, 0], [w - 1, 0], [0, h - 1], [w - 1, h - 1]], dtype=float) - c0
    rc = corners @ R.T
    W = int(math.ceil(rc[:, 0].max() - rc[:, 0].min())) + 3
    H = int(math.ceil(rc[:, 1].max() - rc[:, 1].min())) + 3
    c1 = np.array([(W - 1) / 2, (H - 1) / 2])
    yy, xx = np.mgrid[0:H, 0:W]
    q = np.stack([xx.ravel() - c1[0], yy.ravel() - c1[1]], axis=1) @ R  # R^T aplicado
    ox = np.round(q[:, 0] + c0[0]).astype(int)
    oy = np.round(q[:, 1] + c0[1]).astype(int)
    ok = (ox >= 0) & (ox < w) & (oy >= 0) & (oy < h)
    rmask = np.zeros(H * W, dtype=bool)
    rmask[ok] = comp[oy[ok], ox[ok]]
    rmask = rmask.reshape(H, W)

    def to_orig(x: float, y: float) -> Tuple[float, float]:
        v = R.T @ np.array([x - c1[0], y - c1[1]])
        return float(v[0] + c0[0]), float(v[1] + c0[1])

    def to_rot(x: float, y: float) -> Tuple[float, float]:
        v = R @ np.array([x - c0[0], y - c0[1]])
        return float(v[0] + c1[0]), float(v[1] + c1[1])

    return rmask, to_orig, to_rot


def _emit_tatami(st: _Stitcher, comp: np.ndarray, spacing_px: float,
                 angle_deg: float = 0.0, stitch_mm: float = FILL_STITCH_MM,
                 travel: Optional[np.ndarray] = None) -> None:
    """Relleno por filas cortas y escalonadas, en el ángulo indicado, agrupado en
    secciones para cortar el hilo lo menos posible."""
    if travel is None:
        travel = _ndi.binary_dilation(comp, iterations=1)
    if angle_deg % 180:
        rmask, to_orig, to_rot = _rotated_grid(comp, angle_deg)
    else:
        rmask = comp
        to_orig = to_rot = lambda x, y: (float(x), float(y))
    stride = max(1.0, float(spacing_px))
    rows = _sample_rows_for_fill(rmask, stride)
    spans: List[List[Tuple[int, int]]] = []
    for y in rows:
        r = rmask[y].astype(np.int8)
        ch = np.diff(np.pad(r, (1, 1)))
        starts = np.flatnonzero(ch == 1)
        ends = np.flatnonzero(ch == -1) - 1
        spans.append([(int(a), int(b)) for a, b in zip(starts, ends)])
    used = [[False] * len(s) for s in spans]
    fill_len = stitch_mm * RES_PX_PER_MM

    def stitch_span(ri: int, si: int, left_to_right: bool) -> None:
        a, b = spans[ri][si]
        y = rows[ri]
        if b - a < 2:
            a, b = a - 1, b + 1
        offset = (ri % 3) * fill_len / 3  # escalonado: los pinchazos no se alinean
        xs = [x for x in np.arange(a + offset, b, fill_len) if a + 1 < x < b - 1]
        xs = [a] + xs + [b]
        if not left_to_right:
            xs = xs[::-1]
        start = st.pes(*to_orig(xs[0], y))
        inside = st.pos is not None and _segment_inside(st, travel, st.pos, start)
        st.travel_to(start, inside)
        for x in xs[1:]:
            st.stitch_to(st.pes(*to_orig(x, y)))

    remaining = sum(len(s) for s in spans)
    while remaining:
        here_o = _pos_px(st)
        here = None if here_o is None else to_rot(*here_o)
        best = None
        for ri, row_spans in enumerate(spans):
            for si, (a, b) in enumerate(row_spans):
                if used[ri][si]:
                    continue
                if here is None:
                    best = (0.0, ri, si)
                    break
                d = min(math.hypot(a - here[0], rows[ri] - here[1]),
                        math.hypot(b - here[0], rows[ri] - here[1]))
                if best is None or d < best[0]:
                    best = (d, ri, si)
            if here is None and best is not None:
                break
        _, ri, si = best
        a, b = spans[ri][si]
        ltr = True if here is None else abs(a - here[0]) <= abs(b - here[0])
        while True:
            used[ri][si] = True
            remaining -= 1
            stitch_span(ri, si, ltr)
            end_x = spans[ri][si][1] if ltr else spans[ri][si][0]
            a0, b0 = spans[ri][si]
            nxt = None
            for nri in (ri + 1, ri - 1):
                if not 0 <= nri < len(spans):
                    continue
                for nsi, (a1, b1) in enumerate(spans[nri]):
                    if used[nri][nsi] or b1 < a0 - stride or a1 > b0 + stride:
                        continue
                    near = b1 if ltr else a1
                    d = abs(near - end_x)
                    if nxt is None or d < nxt[0]:
                        nxt = (d, nri, nsi)
                if nxt is not None:
                    break
            if nxt is None:
                break
            _, ri, si = nxt
            ltr = not ltr


def _emit_fill(st: _Stitcher, comp: np.ndarray, spacing_px: float,
               angle_deg: float = FILL_ANGLE_DEG) -> None:
    """Relleno prolijo para áreas anchas:
      1. contorno corrido 0,3 mm hacia adentro (marca el borde),
      2. base de refuerzo cruzada (-45°, filas cada 2 mm) que sostiene la tela,
      3. relleno final a 45° con puntadas cortas escalonadas y filas tupidas."""
    inset = UNDERLAY_INSET_MM * RES_PX_PER_MM
    dist = _ndi.distance_transform_edt(np.pad(comp, 1))
    inner = dist[1:-1, 1:-1] > inset
    travel = _ndi.binary_dilation(comp, iterations=1)
    if inner.any():
        curves = [c - 1 for c in _contours_at(dist, inset)]
        _run_curves(st, curves, travel, STITCH_LENGTH_MM * RES_PX_PER_MM)
        _emit_tatami(st, inner, UNDERLAY_SPACING_MM * RES_PX_PER_MM,
                     angle_deg=angle_deg + 90, stitch_mm=UNDERLAY_STITCH_MM,
                     travel=travel)
    _emit_tatami(st, comp, spacing_px, angle_deg=angle_deg,
                 stitch_mm=FILL_STITCH_MM, travel=travel)


# ---------------------------------------------------------------------------
# Puntada satén / cordón (zigzag a lo ancho de la franja)
# ---------------------------------------------------------------------------

_NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def _trace_skeleton(skel: np.ndarray) -> List[Tuple[List[Tuple[int, int]], bool]]:
    """Convierte un esqueleto (1 px) en tramos [(puntos (y,x), es_cerrado)]."""
    pts = set(zip(*np.nonzero(skel)))
    if not pts:
        return []

    def nbs(p):
        y, x = p
        return [(y + dy, x + dx) for dy, dx in _NB8 if (y + dy, x + dx) in pts]

    deg = {p: len(nbs(p)) for p in pts}
    nodes = {p for p, d in deg.items() if d != 2}
    used_edges = set()
    paths: List[Tuple[List[Tuple[int, int]], bool]] = []

    def walk(start, first):
        path = [start, first]
        used_edges.add((start, first)); used_edges.add((first, start))
        prev, cur = start, first
        while cur not in nodes:
            nxt = [q for q in nbs(cur) if q != prev and (cur, q) not in used_edges]
            if not nxt:
                break
            # preferir vecinos ortogonales (evita atajos en esquinas)
            nxt.sort(key=lambda q: abs(q[0] - cur[0]) + abs(q[1] - cur[1]))
            q = nxt[0]
            used_edges.add((cur, q)); used_edges.add((q, cur))
            path.append(q)
            prev, cur = cur, q
            if cur == start:
                break
        return path

    for n0 in nodes:
        for q in nbs(n0):
            if (n0, q) not in used_edges:
                paths.append((walk(n0, q), False))
    # Bucles sin nodos (p. ej. un anillo perfecto)
    visited = {p for path, _ in paths for p in path} | nodes
    for p in sorted(pts):
        if p in visited:
            continue
        nodes.add(p)
        loop = walk(p, nbs(p)[0]) if nbs(p) else [p]
        nodes.discard(p)
        visited.update(loop)
        paths.append((loop, len(loop) > 3 and loop[0] == loop[-1]))
    return paths


def _smooth_path(xy: np.ndarray, closed: bool, win: int = 5) -> np.ndarray:
    if len(xy) < win:
        return xy
    k = np.ones(win) / win
    if closed:
        body = xy[:-1]
        ext = np.vstack([body[-win:], body, body[:win]])
        sm = np.stack([np.convolve(ext[:, i], k, mode="same") for i in (0, 1)], axis=1)
        sm = sm[win:win + len(body)]
        return np.vstack([sm, sm[:1]])
    sm = np.stack([np.convolve(xy[:, i], k, mode="same") for i in (0, 1)], axis=1)
    half = win // 2
    sm[:half] = xy[:half]
    sm[-half:] = xy[-half:]
    return sm


def _resample_open(xy: np.ndarray, step: float) -> np.ndarray:
    seg = np.hypot(*np.diff(xy, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    if cum[-1] < step:
        return xy[[0, -1]] if len(xy) > 1 else xy
    n = max(2, int(round(cum[-1] / step)) + 1)
    t = np.linspace(0, cum[-1], n)
    return np.stack([np.interp(t, cum, xy[:, 0]), np.interp(t, cum, xy[:, 1])], axis=1)


def _satin_branches(comp: np.ndarray) -> Tuple[List[Tuple[np.ndarray, bool]], np.ndarray]:
    """Ejes centrales (x,y en px) de una franja, sin ramitas cortas."""
    dist = _ndi.distance_transform_edt(np.pad(comp, 1))[1:-1, 1:-1]
    skel = _skeletonize(comp)
    branches = []
    for path, closed in _trace_skeleton(skel):
        if len(path) < 2:
            continue
        arr = np.array([(x, y) for y, x in path], dtype=float)
        length = float(np.hypot(*np.diff(arr, axis=0).T).sum())
        # Ramita que termina en punta y es más corta que el ancho local → espolón
        ends = [path[0], path[-1]]
        is_spur = (not closed) and any(
            sum(1 for dy, dx in _NB8 if skel[min(max(e[0] + dy, 0), skel.shape[0] - 1),
                                              min(max(e[1] + dx, 0), skel.shape[1] - 1)]) <= 1
            for e in ends
        )
        local_w = float(max(dist[path[0]], dist[path[-1]]))
        if is_spur and length < 2.2 * local_w:
            continue
        if not closed and length < 1.2 * local_w:  # puente corto entre cruces
            continue
        # Un tramo que vuelve a su inicio (anillo con una ramita) también es cerrado
        if not closed and len(path) > 8 and \
                abs(path[0][0] - path[-1][0]) <= 2 and abs(path[0][1] - path[-1][1]) <= 2:
            closed = True
        branches.append((arr, closed))
    return branches, dist


def _emit_satin(st: _Stitcher, comp: np.ndarray, branches, dist: np.ndarray,
                spacing_px: float, density_mm: Optional[float] = None) -> None:
    """Satén: zigzag de lado a lado de la franja cada SATIN_DENSITY_MM, con
    refuerzo (underlay) de puntada corrida por el centro antes del zigzag."""
    density = (density_mm / 2 if density_mm else SATIN_DENSITY_MM) * RES_PX_PER_MM
    min_half = SATIN_MIN_WIDTH_MM * RES_PX_PER_MM / 2
    max_half = SATIN_MAX_WIDTH_MM * RES_PX_PER_MM / 2
    pull = SATIN_PULL_MM * RES_PX_PER_MM
    travel = _ndi.binary_dilation(comp, iterations=2)
    h, w = dist.shape
    sewn = Image.new("L", (w, h), 0)          # lo que el satén cubre de verdad
    sewn_draw = ImageDraw.Draw(sewn)
    thread_px = max(1, round(0.4 * RES_PX_PER_MM))

    pending = list(branches)
    while pending:
        here = _pos_px(st)
        if here is not None:
            def _d(b):
                a = b[0]
                return min(((a[0] - here) ** 2).sum(), ((a[-1] - here) ** 2).sum())
            pending.sort(key=_d)
        arr, closed = pending.pop(0)
        if here is not None and not closed and \
                ((arr[-1] - here) ** 2).sum() < ((arr[0] - here) ** 2).sum():
            arr = arr[::-1]
        if closed:
            arr = _rotate_to_nearest(arr, here)
        # Eje suavizado: el esqueleto en píxeles es escalonado y daría puntadas torcidas
        arr = _resample_open(arr, 1.0)
        if closed and not np.allclose(arr[0], arr[-1]):
            arr = np.vstack([arr, arr[:1]])
        arr = _smooth_path(arr, closed, win=max(5, int(1.5 * RES_PX_PER_MM) | 1))
        center = _resample_open(arr, density)
        if len(center) < 2:
            continue

        # 1) Refuerzo central (underlay) ida, para fijar la tela
        under = _resample_open(arr, STITCH_LENGTH_MM * RES_PX_PER_MM)
        start = st.pes(*under[0])
        inside = st.pos is not None and _segment_inside(st, travel, st.pos, start)
        st.travel_to(start, inside)
        for p in under[1:]:
            st.stitch_to(st.pes(*p))

        # 2) Satén de vuelta, alternando lados, perpendicular al eje
        center = center[::-1]
        n = len(center)
        k = max(1, int(round(0.6 * RES_PX_PER_MM / density)))  # tangente sobre ±0,6 mm
        idx = np.arange(n)
        if closed:
            body = n - 1
            ia = (idx - k) % body
            ib = (idx + k) % body
        else:
            ia = np.clip(idx - k, 0, n - 1)
            ib = np.clip(idx + k, 0, n - 1)
        t = center[ib] - center[ia]
        tl = np.hypot(t[:, 0], t[:, 1])
        tl[tl == 0] = 1.0
        normals = np.stack([-t[:, 1] / tl, t[:, 0] / tl], axis=1)
        yi = np.clip(np.round(center[:, 1]).astype(int), 0, h - 1)
        xi = np.clip(np.round(center[:, 0]).astype(int), 0, w - 1)
        halves = dist[yi, xi].astype(float)
        win = max(3, int(RES_PX_PER_MM / density) | 1)  # ancho promediado sobre ~1 mm
        halves = np.convolve(np.pad(halves, win // 2, mode="edge"), np.ones(win) / win, "valid")
        # En los cruces (M, V, E) el ancho medido se infla y abre un abanico:
        # limitar al ancho típico del trazo
        halves = np.minimum(halves, 1.25 * float(np.median(halves)))
        halves = np.clip(halves + pull, min_half, max_half)
        if closed and n > 4:
            # Cerrar el anillo: seguir SATIN_OVERLAP_MM más allá del inicio
            m = min(n - 2, max(2, int(round(SATIN_OVERLAP_MM * RES_PX_PER_MM / density))))
            center = np.vstack([center, center[1:m + 1]])
            normals = np.vstack([normals, normals[1:m + 1]])
            halves = np.concatenate([halves, halves[1:m + 1]])
            n = len(center)
        prev_pt = None
        for i in range(n):
            side = 1 if i % 2 == 0 else -1
            cx, cy = center[i]
            nx, ny = normals[i]
            pt = (cx + side * nx * halves[i], cy + side * ny * halves[i])
            st.stitch_to(st.pes(*pt))
            if prev_pt is not None:
                sewn_draw.line([prev_pt, pt], fill=255, width=thread_px)
            prev_pt = pt

    # Esquinas y puntas que el satén no alcanzó (p. ej. vértices de N, E, M):
    # se completan con relleno tupido para que la letra quede entera
    rest = comp & ~(np.asarray(sewn, dtype=np.uint8) > 0)
    rest = _ndi.binary_opening(rest)
    labels, nlab = _ndi.label(rest)
    min_px = 0.25 * RES_PX_PER_MM ** 2
    for li in range(1, nlab + 1):
        piece = labels == li
        if piece.sum() < min_px:
            continue
        piece = _ndi.binary_dilation(piece, iterations=1) & comp
        _emit_tatami(st, piece, spacing_px, angle_deg=FILL_ANGLE_DEG,
                     stitch_mm=FILL_STITCH_MM, travel=travel)


def _skeleton_length_px(branches) -> float:
    return sum(float(np.hypot(*np.diff(a, axis=0).T).sum()) for a, _ in branches)


def _emit_region(st: _Stitcher, comp: np.ndarray, thick_mm: float, spacing_px: float,
                 exact: Optional[np.ndarray] = None) -> str:
    if thick_mm <= SATIN_MAX_WIDTH_MM and _count_holes(comp) <= MAX_HOLES_CONTOUR:
        # El satén (letras, trazos, anillos) se calcula sobre la forma real, sin el
        # solape entre colores: así las letras no engordan ni se cierran sus huecos
        if exact is not None and exact.any():
            comp = exact
            # Trazos gruesos (letras en negrita) se afinan levemente para verse prolijos
            if thick_mm >= 1.5 and SATIN_THIN_PX:
                thinner = _ndi.binary_erosion(comp, iterations=SATIN_THIN_PX)
                if thinner.sum() > 0.6 * comp.sum():
                    comp = thinner
        branches, dist = _satin_branches(comp)
        length = _skeleton_length_px(branches)
        # Franja alargada (anillo, letra, trazo) → satén / cordón
        if branches and length >= 3 * float(dist.max()) and \
                length >= SATIN_MIN_LENGTH_MM * RES_PX_PER_MM:
            _emit_satin(st, comp, branches, dist, spacing_px)
            return "saten"
        # Mancha pequeña y redondeada → relleno que sigue el contorno
        _emit_contour_fill(st, comp, spacing_px)
        return "contorno"
    _emit_fill(st, comp, spacing_px)
    return "tatami"


def _count_holes(comp: np.ndarray) -> int:
    _, n_bg = _ndi.label(~np.pad(comp, 1))
    return n_bg - 1


def _region_thickness_mm(comp: np.ndarray) -> float:
    return 2 * float(_ndi.distance_transform_edt(np.pad(comp, 1)).max()) / RES_PX_PER_MM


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

    img = Image.new("RGB", (pw, ph), (58, 60, 66))  # tela oscura: se ven hilos claros
    draw_ctx = ImageDraw.Draw(img)

    color_idx = 0
    current_seg: List[Tuple[int, int]] = []

    # Grosor real del hilo (~0,4 mm) y marca de cada pinchazo de aguja, para que
    # se vea puntada por puntada y no como líneas continuas
    px_per_unit = dw / range_x
    thread_w = max(2, round(THREAD_WIDTH_MM * 10 * px_per_unit))

    def _flush() -> None:
        if len(current_seg) >= 2:
            ci = min(color_idx, len(palette_colors) - 1)
            r, g, b = palette_colors[ci]
            shade = (int(r * 0.55), int(g * 0.55), int(b * 0.55))
            for a, b2 in zip(current_seg, current_seg[1:]):
                draw_ctx.line([a, b2], fill=(r, g, b), width=thread_w)
            if thread_w >= 3:
                for x, y in current_seg:
                    draw_ctx.point((x, y), fill=shade)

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
        "thread_frac": THREAD_WIDTH_MM * 10 / rx,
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
    """Convierte una imagen raster en un archivo de bordado Brother PES."""
    if pyembroidery is None:
        raise ValueError(
            "Falta la dependencia pyembroidery. Instala los paquetes de requirements.txt "
            "y reinicia la aplicación."
        )
    if _ndi is None or _find_contours is None or _skeletonize is None:
        raise ValueError(
            "Falta scikit-image (incluye scipy). Instala los paquetes de requirements.txt "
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
    if not 0.35 <= row_spacing_mm <= 1.0:
        raise ValueError("La separación entre filas debe estar entre 0,35 y 1 mm.")
    if pes_version not in (1, 6):
        raise ValueError("La versión PES debe ser 1 o 6.")

    image = _read_image(image_bytes)
    src_w, src_h = image.size
    actual_height_mm = design_width_mm * src_h / src_w
    if actual_height_mm > hoop_height_mm - 2 * HOOP_MARGIN_MM:
        raise ValueError(
            f"El diseño mide aprox. {actual_height_mm:.1f} mm de alto "
            "y no cabe en el bastidor con margen. Reduce su ancho."
        )

    layers, actual_height_mm, preview_rgb = _segment_colors(
        image, design_width_mm, max_colors, remove_light_background
    )
    spacing_px = row_spacing_mm * RES_PX_PER_MM
    min_px = MIN_REGION_MM2 * RES_PX_PER_MM ** 2

    # Separar cada color en zonas conectadas (recortadas a su caja) y clasificarlas
    plan = []
    for rgb, mask in layers:
        # Compensación de tirón: solapa levemente con los colores vecinos
        grown = _ndi.binary_dilation(mask, iterations=PULL_COMP_PX) if PULL_COMP_PX else mask
        labels, nlab = _ndi.label(grown)
        regions = []
        fill_area = 0
        total = 0
        for li, sl in enumerate(_ndi.find_objects(labels), start=1):
            if sl is None:
                continue
            y0, x0 = max(0, sl[0].start - 2), max(0, sl[1].start - 2)
            y1 = min(labels.shape[0], sl[0].stop + 2)
            x1 = min(labels.shape[1], sl[1].stop + 2)
            comp = labels[y0:y1, x0:x1] == li
            area = int(comp.sum())
            if area < min_px:
                continue
            thick = _region_thickness_mm(comp)
            if thick > CONTOUR_MAX_THICK_MM:
                fill_area += area
            total += area
            exact = comp & mask[y0:y1, x0:x1]   # forma real, sin el solape
            regions.append((comp, x0, y0, thick, exact))
        if regions:
            # Primero los fondos grandes; al final bordes/franjas (quedan encima)
            plan.append(((fill_area / total) <= 0.5, -total, rgb, regions))
    plan.sort(key=lambda t: (t[0], t[1]))

    palette_colors = [rgb for _, _, rgb, _ in plan]
    n = len(palette_colors)
    pattern = pyembroidery.EmbPattern()
    pattern.metadata("name", "Costuras Loreto")
    for ci, (r, g, b) in enumerate(palette_colors):
        thread = pyembroidery.EmbThread()
        thread.color = (r << 16) | (g << 8) | b
        thread.name = f"Hilo {ci + 1}"
        pattern.add_thread(thread)

    st = _Stitcher(pattern, n)
    kinds = set()
    for ci, (_, _, _, regions) in enumerate(plan):
        st.new_color(ci)
        pending = list(regions)
        while pending:
            k = 0
            if st.pos is not None:
                hx = st.pos[0] * RES_PX_PER_MM / 10
                hy = st.pos[1] * RES_PX_PER_MM / 10
                def _d(reg) -> float:
                    c, ox, oy, _, _ = reg
                    dx = max(ox - hx, 0, hx - (ox + c.shape[1]))
                    dy = max(oy - hy, 0, hy - (oy + c.shape[0]))
                    return dx * dx + dy * dy
                k = min(range(len(pending)), key=lambda i: _d(pending[i]))
            comp, st.ox, st.oy, thick, exact = pending.pop(k)
            kinds.add(_emit_region(st, comp, thick, spacing_px, exact))

    if st.sc == 0:
        raise ValueError(
            "No se pudieron generar puntadas. Prueba con un dibujo de formas más grandes."
        )
    st._tie_off()
    pattern.trim()
    pattern.end()

    output = io.BytesIO()
    pyembroidery.write_pes(pattern, output, {"version": pes_version, "pes version": pes_version})

    # Contar las puntadas tal como quedaron en el archivo (el codificador PES
    # puede agregar alguna al ajustar saltos): es lo que bordará la máquina.
    try:
        written = pyembroidery.read_pes(io.BytesIO(output.getvalue()))
        per_color = [0] * n
        k = 0
        for _, _, cmd in written.stitches:
            cmd &= pyembroidery.COMMAND_MASK
            if cmd == pyembroidery.COLOR_CHANGE:
                k = min(k + 1, n - 1)
            elif cmd == pyembroidery.STITCH:
                per_color[k] += 1
        if sum(per_color):
            st.cs = per_color
            st.sc = sum(per_color)
    except Exception:
        pass

    stitch_preview_png = _generate_stitch_preview_png(pattern, palette_colors)
    animation_data = _extract_animation_data(pattern, palette_colors)

    prev_buf = io.BytesIO()
    Image.fromarray(preview_rgb, mode="RGB").save(prev_buf, format="PNG")

    names = {"saten": "satén / cordón", "tatami": "relleno tupido 45° con base de refuerzo",
             "contorno": "relleno que sigue el contorno", "corrida": "puntada corrida"}
    stitch_type = "Relleno por zonas · " + " + ".join(
        names[k] for k in ("saten", "tatami", "contorno", "corrida") if k in kinds
    )

    return {
        "file_bytes":         output.getvalue(),
        "stitch_count":       st.sc,
        "trim_count":         st.tc,
        "stitch_type":        stitch_type,
        "row_spacing_mm":     row_spacing_mm,
        "stitch_preview_png": stitch_preview_png,
        "thread_steps": [
            {
                "step":             i + 1,
                "color":            "#{:02X}{:02X}{:02X}".format(*palette_colors[i]),
                "stitch_count":     st.cs[i],
                "thread_length_mm": round(st.tm[i], 1),
                "trim_count":       st.ct[i],
            }
            for i in range(n)
        ],
        "colors":         ["#{:02X}{:02X}{:02X}".format(*c) for c in palette_colors],
        "width_mm":       design_width_mm,
        "height_mm":      actual_height_mm,
        "pes_version":    pes_version,
        "preview_png":    prev_buf.getvalue(),
        "animation_data": animation_data,
    }
