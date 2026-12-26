"""Editor de bordado: el diseño como objetos editables.

Cada objeto (una zona del dibujo o un texto) guarda su forma en milímetros y
sus propiedades de bordado:

  · tipo de puntada  auto | saten | tatami (relleno) | corrida
  · densidad (mm entre puntadas / filas) y ángulo del relleno
  · color de hilo
  · posición, escala y rotación dentro del bastidor
  · orden en la secuencia de bordado

`design_from_image` arma el diseño inicial a partir de una imagen (zonas por
color, separando rellenos y trazos), `add_text_object` agrega nombres o frases,
`apply_editor_changes` aplica lo que el usuario cambió en el editor y
`build_pes_from_design` genera el PES respetando lo elegido en cada objeto.
"""
from __future__ import annotations

import copy
import io
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from etapa_06_bordado import digitalizador_pes as dp

RES = dp.RES_PX_PER_MM          # 8 px/mm, igual que el motor de puntadas
HOOP_MARGIN_MM = dp.HOOP_MARGIN_MM

STITCH_TYPES: Dict[str, str] = {
    "auto": "Automática",
    "saten": "Satén",
    "tatami": "Relleno",
    "corrida": "Corrida",
}
DEFAULT_DENSITY = {"auto": 0.4, "saten": 0.36, "tatami": 0.4, "corrida": 2.0}

# Paleta de hilos de bordar (tonos habituales de poliéster 40 wt)
THREAD_PALETTE: List[Tuple[str, str]] = [
    ("Blanco", "#F7F7F2"), ("Marfil", "#EFE6CC"), ("Negro", "#1C1C1C"), ("Gris plata", "#A7A9AC"),
    ("Gris oscuro", "#55575B"), ("Rojo", "#C8102E"), ("Burdeo", "#7A1F2B"), ("Rosado", "#F4A6C0"),
    ("Fucsia", "#D6247A"), ("Naranjo", "#F47B20"), ("Amarillo", "#FFD100"), ("Dorado", "#E8B21A"),
    ("Mostaza", "#C99A2E"), ("Verde limón", "#97D700"), ("Verde", "#2E8B3C"), ("Verde botella", "#0F5132"),
    ("Turquesa", "#00A3AD"), ("Celeste", "#7FC8F0"), ("Azul rey", "#1F4FA3"), ("Azul marino", "#14213D"),
    ("Lila", "#B39DDB"), ("Morado", "#5B2C83"), ("Café", "#6B4226"), ("Beige", "#D8C3A5"),
    ("Piel", "#E8B796"),
]

# Fuentes: se usan las del sistema si existen (Windows / Linux); si no, la de Pillow
FONT_CANDIDATES: Dict[str, List[str]] = {
    "Sans negrita": ["arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"],
    "Sans": ["arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"],
    "Serif": ["timesbd.ttf", "georgiab.ttf", "DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf"],
    "Manuscrita": ["segoesc.ttf", "segoescb.ttf", "comicbd.ttf", "DejaVuSans-BoldOblique.ttf"],
    "Redondeada": ["comicbd.ttf", "comic.ttf", "DejaVuSansCondensed-Bold.ttf"],
}
FONT_DIRS = [
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
    os.path.expanduser(r"~\AppData\Local\Microsoft\Windows\Fonts"),
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype",
    "/Library/Fonts",
    "/System/Library/Fonts/Supplemental",
]


def _find_font_file(name: str) -> Optional[str]:
    for filename in FONT_CANDIDATES.get(name, []):
        for folder in FONT_DIRS:
            path = os.path.join(folder, filename)
            if os.path.isfile(path):
                return path
    return None


def available_fonts() -> List[str]:
    """Fuentes que se pueden usar en este equipo (siempre al menos una)."""
    found = [n for n in FONT_CANDIDATES if _find_font_file(n)]
    return found or ["Sans negrita"]


def _load_font(name: str, size_px: int) -> ImageFont.ImageFont:
    path = _find_font_file(name) or _find_font_file("Sans negrita")
    if path:
        return ImageFont.truetype(path, size_px)
    return ImageFont.load_default(size=size_px)


# ---------------------------------------------------------------------------
# Geometría: máscara ↔ anillos (polígonos con huecos, regla par-impar)
# ---------------------------------------------------------------------------

def _mask_to_rings(mask: np.ndarray, mm_per_px: float,
                   tolerance_px: float = 0.7) -> List[List[List[float]]]:
    from skimage.measure import approximate_polygon, find_contours

    padded = np.pad(mask.astype(float), 1)
    rings = []
    for contour in find_contours(padded, 0.5):
        if len(contour) < 4:
            continue
        simple = approximate_polygon(contour, tolerance=tolerance_px)
        if len(simple) < 4:
            continue
        rings.append([[round((c - 1) * mm_per_px, 3), round((r - 1) * mm_per_px, 3)]
                      for r, c in simple[:-1]])
    return rings


def _center_rings(rings: List[List[List[float]]]) -> Tuple[List[List[List[float]]], float, float, float, float]:
    """Centra los anillos en (0,0). Devuelve anillos, ancho, alto, cx, cy."""
    pts = np.array([p for ring in rings for p in ring], dtype=float)
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    centered = [[[round(x - cx, 3), round(y - cy, 3)] for x, y in ring] for ring in rings]
    return centered, float(x1 - x0), float(y1 - y0), float(cx), float(cy)


def _transform_points(obj: Dict[str, Any], ring: List[List[float]]) -> np.ndarray:
    pts = np.array(ring, dtype=float) * float(obj.get("scale", 1.0))
    th = math.radians(float(obj.get("rot", 0.0)))
    c, s = math.cos(th), math.sin(th)
    rot = np.stack([pts[:, 0] * c - pts[:, 1] * s, pts[:, 0] * s + pts[:, 1] * c], axis=1)
    return rot + np.array([float(obj["x"]), float(obj["y"])])


def object_bounds_mm(obj: Dict[str, Any]) -> Tuple[float, float, float, float]:
    pts = np.vstack([_transform_points(obj, r) for r in obj["rings"]])
    return float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())


def object_mask(obj: Dict[str, Any]) -> Tuple[np.ndarray, int, int]:
    """Máscara del objeto ya ubicado en el bastidor: (máscara, x0_px, y0_px)."""
    x0, y0, x1, y1 = object_bounds_mm(obj)
    ox, oy = int(math.floor(x0 * RES)) - 2, int(math.floor(y0 * RES)) - 2
    w = int(math.ceil(x1 * RES)) - ox + 3
    h = int(math.ceil(y1 * RES)) - oy + 3
    mask = np.zeros((h, w), dtype=bool)
    for ring in obj["rings"]:
        pts = _transform_points(obj, ring) * RES - np.array([ox, oy])
        layer = Image.new("1", (w, h), 0)
        ImageDraw.Draw(layer).polygon([tuple(p) for p in pts], fill=1)
        mask ^= np.asarray(layer, dtype=bool)
    return mask, ox, oy


# ---------------------------------------------------------------------------
# Diseño
# ---------------------------------------------------------------------------

def new_design(hoop_w_mm: float, hoop_h_mm: float) -> Dict[str, Any]:
    return {"hoop": {"w": float(hoop_w_mm), "h": float(hoop_h_mm)}, "objects": [], "next_id": 1}


def _new_id(design: Dict[str, Any]) -> str:
    oid = f"o{design['next_id']}"
    design["next_id"] += 1
    return oid


def _color_name(hex_color: str) -> str:
    rgb = np.array([int(hex_color[i:i + 2], 16) for i in (1, 3, 5)])
    best = min(THREAD_PALETTE, key=lambda t: ((np.array(
        [int(t[1][i:i + 2], 16) for i in (1, 3, 5)]) - rgb) ** 2).sum())
    return best[0]


def design_from_image(
    image_bytes: bytes,
    hoop_w_mm: float,
    hoop_h_mm: float,
    design_width_mm: float,
    max_colors: int = 8,
    remove_light_background: bool = True,
) -> Dict[str, Any]:
    """Convierte una imagen en un diseño editable: por cada color, un objeto de
    rellenos (zonas anchas) y otro de trazos (letras, bordes, anillos)."""
    if design_width_mm > hoop_w_mm - 2 * HOOP_MARGIN_MM:
        raise ValueError("El diseño no cabe en el ancho del bastidor con 5 mm de margen.")
    image = dp._read_image(image_bytes)
    layers, height_mm, _ = dp._segment_colors(image, design_width_mm, max_colors,
                                              remove_light_background)
    if height_mm > hoop_h_mm - 2 * HOOP_MARGIN_MM:
        raise ValueError(
            f"El diseño mide aprox. {height_mm:.0f} mm de alto y no cabe en el bastidor. Reduce su ancho."
        )
    design = new_design(hoop_w_mm, hoop_h_mm)
    off_x = (hoop_w_mm - design_width_mm) / 2
    off_y = (hoop_h_mm - height_mm) / 2
    min_px = dp.MIN_REGION_MM2 * RES ** 2
    groups = []
    for rgb, mask in layers:
        labels, n = dp._ndi.label(mask)
        fill = np.zeros_like(mask)
        strokes = np.zeros_like(mask)
        for li, sl in enumerate(dp._ndi.find_objects(labels), start=1):
            if sl is None:
                continue
            comp = labels[sl] == li
            if comp.sum() < min_px:
                continue
            thick = dp._region_thickness_mm(comp)
            if thick <= dp.SATIN_MAX_WIDTH_MM and dp._count_holes(comp) <= dp.MAX_HOLES_CONTOUR:
                strokes[sl] |= comp
            else:
                fill[sl] |= comp
        color = "#{:02X}{:02X}{:02X}".format(*rgb)
        for kind, m, stitch in (("relleno", fill, "tatami"), ("trazos", strokes, "saten")):
            if m.sum() >= min_px:
                groups.append((kind == "trazos", -int(m.sum()), kind, m, stitch, color))
    # Primero los rellenos grandes, al final trazos y bordes (quedan encima)
    groups.sort(key=lambda g: (g[0], g[1]))
    for _, _, kind, m, stitch, color in groups:
        rings = _mask_to_rings(m, 1.0 / RES)
        if not rings:
            continue
        rings, w, h, cx, cy = _center_rings(rings)
        design["objects"].append({
            "id": _new_id(design),
            "name": f"{_color_name(color)} · {kind}",
            "kind": "zona",
            "color": color,
            "stitch": stitch,
            "density": DEFAULT_DENSITY[stitch],
            "angle": dp.FILL_ANGLE_DEG,
            "x": round(off_x + cx, 2), "y": round(off_y + cy, 2),
            "scale": 1.0, "rot": 0.0,
            "w": round(w, 2), "h": round(h, 2),
            "visible": True,
            "rings": rings,
        })
    if not design["objects"]:
        raise ValueError("No se encontró un motivo visible en la imagen.")
    return design


def _text_rings(text: str, font_name: str, size_mm: float,
                align: str = "center") -> List[List[List[float]]]:
    """Anillos del texto con mayúsculas de `size_mm` de alto."""
    text = text.strip("\n") or " "
    font_px = 160
    font = _load_font(font_name, font_px)
    probe = Image.new("L", (10, 10))
    cap = ImageDraw.Draw(probe).textbbox((0, 0), "H", font=font)
    cap_h = max(1, cap[3] - cap[1])
    box = ImageDraw.Draw(probe).multiline_textbbox((0, 0), text, font=font, align=align,
                                                   spacing=int(font_px * 0.25))
    w, h = int(math.ceil(box[2] - box[0])) + 20, int(math.ceil(box[3] - box[1])) + 20
    canvas = Image.new("L", (w, h), 0)
    ImageDraw.Draw(canvas).multiline_text((10 - box[0], 10 - box[1]), text, font=font, fill=255,
                                          align=align, spacing=int(font_px * 0.25))
    mask = np.asarray(canvas) > 127
    if not mask.any():
        raise ValueError("El texto no tiene letras visibles.")
    mm_per_px = size_mm / cap_h
    return _mask_to_rings(mask, mm_per_px, tolerance_px=0.8)


def add_text_object(design: Dict[str, Any], text: str, size_mm: float = 8.0,
                    font: str = "Sans negrita", color: str = "#F7F7F2",
                    align: str = "center", x: Optional[float] = None,
                    y: Optional[float] = None) -> Dict[str, Any]:
    """Agrega un texto bordado (una o varias líneas) al diseño."""
    if not text.strip():
        raise ValueError("Escribe el texto a bordar.")
    if not 3.0 <= size_mm <= 60.0:
        raise ValueError("El alto de las letras debe estar entre 3 y 60 mm.")
    rings, w, h, _, _ = _center_rings(_text_rings(text, font, size_mm, align))
    obj = {
        "id": _new_id(design),
        "name": f"Texto · {text.strip().splitlines()[0][:18]}",
        "kind": "texto",
        "text": text, "font": font, "size": float(size_mm), "align": align,
        "color": color,
        "stitch": "saten",
        "density": DEFAULT_DENSITY["saten"],
        "angle": dp.FILL_ANGLE_DEG,
        "x": round(design["hoop"]["w"] / 2 if x is None else x, 2),
        "y": round(design["hoop"]["h"] / 2 if y is None else y, 2),
        "scale": 1.0, "rot": 0.0,
        "w": round(w, 2), "h": round(h, 2),
        "visible": True,
        "rings": rings,
    }
    design["objects"].append(obj)
    return obj


EDITABLE = ("name", "color", "stitch", "density", "angle", "x", "y", "scale", "rot", "visible")


def apply_editor_changes(design: Dict[str, Any], value: Dict[str, Any]) -> Dict[str, Any]:
    """Aplica al diseño lo que el editor devolvió (propiedades, orden, borrados,
    textos nuevos o editados, duplicados). Devuelve un diseño nuevo."""
    design = copy.deepcopy(design)
    by_id = {o["id"]: o for o in design["objects"]}
    for change in value.get("objects", []):
        obj = by_id.get(change.get("id"))
        if obj is None:
            continue
        for key in EDITABLE:
            if key in change:
                obj[key] = change[key]
        if obj["stitch"] not in STITCH_TYPES:
            obj["stitch"] = "auto"
        obj["density"] = float(min(5.0, max(0.3, float(obj.get("density", 0.4)))))
        obj["scale"] = float(min(5.0, max(0.1, float(obj.get("scale", 1.0)))))
        if obj["kind"] == "texto" and any(
            k in change and change[k] != obj.get(k) for k in ("text", "font", "size", "align")
        ):
            for k in ("text", "font", "size", "align"):
                if k in change:
                    obj[k] = change[k]
            rings, w, h, _, _ = _center_rings(
                _text_rings(obj["text"], obj["font"], float(obj["size"]), obj.get("align", "center")))
            obj.update({"rings": rings, "w": round(w, 2), "h": round(h, 2),
                        "name": f"Texto · {obj['text'].strip().splitlines()[0][:18]}"})
    order = value.get("order")
    if order is not None:
        design["objects"] = [by_id[i] for i in order if i in by_id]
    action = value.get("action") or {}
    if action.get("type") == "add_text":
        add_text_object(design, action.get("text", ""), float(action.get("size", 8.0)),
                        action.get("font", "Sans negrita"), action.get("color", "#F7F7F2"),
                        action.get("align", "center"))
    elif action.get("type") == "duplicate":
        src = next((o for o in design["objects"] if o["id"] == action.get("id")), None)
        if src is not None:
            dup = copy.deepcopy(src)
            dup["id"] = _new_id(design)
            dup["x"] = float(dup["x"]) + 5
            dup["y"] = float(dup["y"]) + 5
            dup["name"] = src["name"] + " (copia)"
            design["objects"].insert(design["objects"].index(src) + 1, dup)
    return design


def editor_payload(design: Dict[str, Any]) -> Dict[str, Any]:
    """Datos para el editor (incluye la forma de cada objeto)."""
    return {
        "hoop": design["hoop"],
        "margin": HOOP_MARGIN_MM,
        "objects": design["objects"],
        "palette": [{"name": n, "hex": h} for n, h in THREAD_PALETTE],
        "stitch_types": STITCH_TYPES,
        "fonts": available_fonts(),
        "default_density": DEFAULT_DENSITY,
    }


# ---------------------------------------------------------------------------
# Generar el PES desde el diseño
# ---------------------------------------------------------------------------

def design_warnings(design: Dict[str, Any]) -> List[str]:
    warnings = []
    hw, hh = design["hoop"]["w"], design["hoop"]["h"]
    for obj in design["objects"]:
        if not obj.get("visible", True):
            continue
        x0, y0, x1, y1 = object_bounds_mm(obj)
        if x0 < HOOP_MARGIN_MM or y0 < HOOP_MARGIN_MM or x1 > hw - HOOP_MARGIN_MM or y1 > hh - HOOP_MARGIN_MM:
            warnings.append(f"«{obj['name']}» queda fuera del área segura del bastidor (5 mm de margen).")
    return warnings


def _emit_object(st: Any, obj: Dict[str, Any], kinds: set) -> None:
    mask, ox, oy = object_mask(obj)
    if not mask.any():
        return
    stitch = obj.get("stitch", "auto")
    density = float(obj.get("density", DEFAULT_DENSITY.get(stitch, 0.4)))
    spacing_px = density * RES
    angle = float(obj.get("angle", dp.FILL_ANGLE_DEG)) + float(obj.get("rot", 0.0))
    min_px = dp.MIN_REGION_MM2 * RES ** 2
    grown_all = dp._ndi.binary_dilation(mask, iterations=dp.PULL_COMP_PX) if stitch in ("tatami", "auto") else mask
    labels, _ = dp._ndi.label(grown_all)
    regions = []
    for li, sl in enumerate(dp._ndi.find_objects(labels), start=1):
        if sl is None:
            continue
        y0, x0 = max(0, sl[0].start - 2), max(0, sl[1].start - 2)
        y1, x1 = min(labels.shape[0], sl[0].stop + 2), min(labels.shape[1], sl[1].stop + 2)
        comp = labels[y0:y1, x0:x1] == li
        if comp.sum() < min_px:
            continue
        regions.append((comp, x0, y0, comp & mask[y0:y1, x0:x1]))
    pending = regions
    while pending:
        k = 0
        if st.pos is not None:
            hx, hy = st.pos[0] * RES / 10, st.pos[1] * RES / 10

            def _d(reg) -> float:
                c, rx, ry, _ = reg
                dx = max(ox + rx - hx, 0, hx - (ox + rx + c.shape[1]))
                dy = max(oy + ry - hy, 0, hy - (oy + ry + c.shape[0]))
                return dx * dx + dy * dy
            k = min(range(len(pending)), key=lambda i: _d(pending[i]))
        comp, rx, ry, exact = pending.pop(k)
        st.ox, st.oy = ox + rx, oy + ry
        thick = dp._region_thickness_mm(comp)
        if stitch == "corrida":
            dp._emit_running_outline(st, exact if exact.any() else comp)
            kinds.add("corrida")
        elif stitch == "tatami":
            if thick <= dp.RUN_MAX_THICK_MM:
                dp._emit_running_outline(st, comp)
                kinds.add("corrida")
            else:
                dp._emit_fill(st, comp, spacing_px, angle_deg=angle)
                kinds.add("tatami")
        elif stitch == "saten":
            shape = exact if exact.any() else comp
            if thick > dp.SATIN_MAX_WIDTH_MM:
                # Satén demasiado ancho se suelta: esa parte va en relleno
                dp._emit_fill(st, comp, spacing_px, angle_deg=angle)
                kinds.add("tatami")
                continue
            if thick >= 1.5 and dp.SATIN_THIN_PX:
                thinner = dp._ndi.binary_erosion(shape, iterations=dp.SATIN_THIN_PX)
                if thinner.sum() > 0.6 * shape.sum():
                    shape = thinner
            branches, dist = dp._satin_branches(shape)
            length = dp._skeleton_length_px(branches)
            if branches and length >= 2 * float(dist.max()):
                dp._emit_satin(st, shape, branches, dist, spacing_px, density_mm=density)
                kinds.add("saten")
            else:
                dp._emit_contour_fill(st, shape, spacing_px)
                kinds.add("contorno")
        else:
            kinds.add(dp._emit_region(st, comp, thick, spacing_px, exact))


def build_pes_from_design(design: Dict[str, Any], pes_version: int = 6) -> Dict[str, Any]:
    """Genera el PES del diseño editado (mismo formato de resultado que
    digitize_image_to_pes, más `warnings`)."""
    if dp.pyembroidery is None:
        raise ValueError("Falta la dependencia pyembroidery (requirements.txt).")
    objects = [o for o in design["objects"] if o.get("visible", True) and o.get("rings")]
    if not objects:
        raise ValueError("El diseño no tiene objetos visibles para bordar.")
    pyemb = dp.pyembroidery

    # Bloques de color en el orden de la secuencia (objetos seguidos del mismo
    # color se bordan sin cambiar de hilo)
    blocks: List[Tuple[str, List[Dict[str, Any]]]] = []
    for obj in objects:
        if blocks and blocks[-1][0].upper() == obj["color"].upper():
            blocks[-1][1].append(obj)
        else:
            blocks.append((obj["color"], [obj]))
    palette = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c, _ in blocks]
    n = len(blocks)
    pattern = pyemb.EmbPattern()
    pattern.metadata("name", "Costuras Loreto")
    for ci, (r, g, b) in enumerate(palette):
        thread = pyemb.EmbThread()
        thread.color = (r << 16) | (g << 8) | b
        thread.name = f"Hilo {ci + 1}"
        pattern.add_thread(thread)
    st = dp._Stitcher(pattern, n)
    kinds: set = set()
    for ci, (_, objs) in enumerate(blocks):
        st.new_color(ci)
        for obj in objs:
            _emit_object(st, obj, kinds)
    if st.sc == 0:
        raise ValueError("No se pudieron generar puntadas: agranda los objetos.")
    st._tie_off()
    pattern.trim()
    pattern.end()

    output = io.BytesIO()
    pyemb.write_pes(pattern, output, {"version": pes_version, "pes version": pes_version})
    try:
        written = pyemb.read_pes(io.BytesIO(output.getvalue()))
        per_color = [0] * n
        k = 0
        for _, _, cmd in written.stitches:
            cmd &= pyemb.COMMAND_MASK
            if cmd == pyemb.COLOR_CHANGE:
                k = min(k + 1, n - 1)
            elif cmd == pyemb.STITCH:
                per_color[k] += 1
        if sum(per_color):
            st.cs, st.sc = per_color, sum(per_color)
    except Exception:
        pass

    # Vista de colores (zonas planas) del diseño
    bounds = np.array([object_bounds_mm(o) for o in objects])
    bx0, by0 = bounds[:, 0].min(), bounds[:, 1].min()
    bx1, by1 = bounds[:, 2].max(), bounds[:, 3].max()
    W = max(1, int(math.ceil((bx1 - bx0) * RES)) + 4)
    H = max(1, int(math.ceil((by1 - by0) * RES)) + 4)
    flat = np.full((H, W, 3), (214, 211, 205), dtype=np.uint8)  # tela gris claro: se ven hilos blancos
    for obj in objects:
        m, ox, oy = object_mask(obj)
        rgb = [int(obj["color"][i:i + 2], 16) for i in (1, 3, 5)]
        x0 = ox - int(math.floor(bx0 * RES)) + 2
        y0 = oy - int(math.floor(by0 * RES)) + 2
        ys, xs = np.nonzero(m)
        ys, xs = ys + y0, xs + x0
        ok = (ys >= 0) & (ys < H) & (xs >= 0) & (xs < W)
        flat[ys[ok], xs[ok]] = rgb
    prev = io.BytesIO()
    Image.fromarray(flat).save(prev, format="PNG")

    names = {"saten": "satén", "tatami": "relleno", "contorno": "relleno de contorno",
             "corrida": "corrida"}
    return {
        "file_bytes": output.getvalue(),
        "stitch_count": st.sc,
        "trim_count": st.tc,
        "stitch_type": "Editor por objetos · " + " + ".join(
            names[k] for k in ("saten", "tatami", "contorno", "corrida") if k in kinds),
        "row_spacing_mm": float(np.median([o.get("density", 0.4) for o in objects])),
        "stitch_preview_png": dp._generate_stitch_preview_png(pattern, palette),
        "thread_steps": [
            {"step": i + 1, "color": blocks[i][0].upper(),
             "stitch_count": st.cs[i], "thread_length_mm": round(st.tm[i], 1),
             "trim_count": st.ct[i]}
            for i in range(n)
        ],
        "colors": [c.upper() for c, _ in blocks],
        "width_mm": round(float(bx1 - bx0), 1),
        "height_mm": round(float(by1 - by0), 1),
        "pes_version": pes_version,
        "preview_png": prev.getvalue(),
        "animation_data": dp._extract_animation_data(pattern, palette),
        "warnings": design_warnings(design),
    }
