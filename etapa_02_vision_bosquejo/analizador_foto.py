"""
Etapa 02C: Reconocimiento de prendas en FOTOS reales (persona con la prenda
puesta, con fondo de paisaje, tienda, etc.).

El analizador de dibujos separa la figura por brillo y, en una foto con fondo,
toma la imagen completa como si fuera la prenda. Aquí se hace distinto:

  1. La prenda se separa por su COLOR: se toma el color dominante del centro
     de la foto (sin piel) y se busca la zona conectada de ese color.
  2. Se ubica la piel que toca a la prenda (cara/cuello/escote, brazos y
     piernas). La piel del fondo (arena, piedra, madera) no toca la prenda.
  3. Con la posición de la prenda respecto del cuerpo (dónde empieza y dónde
     termina entre la cabeza y los pies) se decide el tipo de prenda y el largo;
     con el ancho por altura, la silueta; con la piel visible, mangas y escote.
"""
from __future__ import annotations

import io
import warnings
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

try:
    from scipy import ndimage as _ndi
    from scipy.cluster.vq import kmeans2 as _kmeans2
    from skimage.color import rgb2lab as _rgb2lab
    HAS_PHOTO_DEPS = True
except ImportError:  # scikit-image trae scipy
    HAS_PHOTO_DEPS = False

WORK_SIZE = (240, 320)


def _skin_mask(rgb: np.ndarray) -> np.ndarray:
    """Piel humana en YCrCb (cubre tonos claros a morenos)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cr = (r - y) * 0.713 + 128
    cb = (b - y) * 0.564 + 128
    return (
        (cr > 136) & (cr < 178) & (cb > 80) & (cb < 130)
        & (y > 45) & (r > g) & (r > b) & ((r - g) > 10)
    )


def is_photo_with_background(image: Image.Image) -> bool:
    """True si el borde de la imagen no es un fondo liso (foto real, no dibujo
    ni foto de producto sobre fondo blanco)."""
    small = np.asarray(image.convert("RGB").resize((120, 160)), dtype=float)
    border = np.concatenate([
        small[:4].reshape(-1, 3), small[-4:].reshape(-1, 3),
        small[:, :4].reshape(-1, 3), small[:, -4:].reshape(-1, 3),
    ])
    med = np.median(border, axis=0)
    close = np.sqrt(((border - med) ** 2).sum(axis=1)) < 28
    return close.mean() < 0.7


def shows_a_person(image: Image.Image) -> bool:
    """True si hay piel visible (cara, manos): es una foto de alguien vistiendo
    la prenda aunque el fondo sea liso (estudio, pared, catálogo)."""
    small = np.asarray(image.convert("RGB").resize((120, 160)), dtype=float)
    return _skin_mask(small).mean() >= 0.006


def _row_extent(mask: np.ndarray, y: int) -> Tuple[int, int, int]:
    """(x_min, x_max, ancho) de la fila; ancho 0 si vacía."""
    xs = np.flatnonzero(mask[y])
    if xs.size == 0:
        return 0, 0, 0
    return int(xs[0]), int(xs[-1]), int(xs[-1] - xs[0] + 1)


def _band_width(mask: np.ndarray, y0: float, y1: float) -> float:
    ys = range(max(0, int(y0)), min(mask.shape[0], max(int(y0) + 1, int(y1))))
    widths = [_row_extent(mask, y)[2] for y in ys]
    widths = [w for w in widths if w > 0]
    return float(np.median(widths)) if widths else 0.0


def _segment_candidates(lab: np.ndarray, skin: np.ndarray) -> List[Tuple[np.ndarray, np.ndarray]]:
    """Prendas candidatas: una por ventana (torso, centro, caderas/piernas).
    Con blusa + pantalón salen dos prendas distintas; con un vestido, una sola."""
    h, w = skin.shape
    found: List[Tuple[float, np.ndarray, np.ndarray]] = []
    for (fy0, fy1) in ((0.22, 0.42), (0.35, 0.70), (0.55, 0.80)):
        y0, y1 = int(h * fy0), int(h * fy1)
        x0, x1 = int(w * 0.40), int(w * 0.60)
        window_skin = skin[y0:y1, x0:x1]
        sample = lab[y0:y1, x0:x1][~window_skin]
        if len(sample) < 40:
            continue
        k = min(4, max(1, len(sample) // 80))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            centers, labels = _kmeans2(sample, k, minit="++", seed=7)
        counts = np.bincount(labels, minlength=k)
        main = int(np.argmax(counts))
        color = centers[main]
        share = counts[main] / counts.sum()
        dist = np.sqrt(((lab - color) ** 2).sum(axis=-1))
        # Umbral adaptativo: la misma tela con luz y sombra
        spread = np.sqrt(((sample[labels == main] - color) ** 2).sum(axis=1))
        thr = float(np.clip(np.percentile(spread, 90) * 1.6, 14, 30))
        raw = (dist < thr) & ~skin
        mask = _ndi.binary_closing(raw, iterations=2)
        mask = _ndi.binary_opening(mask, iterations=1)
        labels_img, n = _ndi.label(mask)
        if n == 0:
            continue
        hits = np.bincount(labels_img[y0:y1, x0:x1].ravel(), minlength=n + 1)
        hits[0] = 0
        comp = labels_img == int(np.argmax(hits))
        comp = _ndi.binary_fill_holes(comp)
        ys, xs = np.nonzero(comp)
        if not len(ys):
            continue
        # Máscara sin cerrar: conserva el hueco angosto entre las piernas
        raw_comp = raw & _ndi.binary_dilation(comp, iterations=1)
        area = comp.mean()
        touches_sides = xs.min() <= 1 and xs.max() >= w - 2
        centered = 0.25 * w <= xs.mean() <= 0.75 * w
        if area < 0.025 or area > 0.65 or touches_sides or not centered:
            continue
        score = share * min(area / 0.12, 1.5)
        dup = False
        for i, (sc, other, other_raw) in enumerate(found):
            inter = (comp & other).sum()
            if inter / min(comp.sum(), other.sum()) > 0.5:
                dup = True
                if score > sc:
                    found[i] = (score, comp, raw_comp)
                break
        if not dup:
            found.append((score, comp, raw_comp))
    return [(m, r) for _, m, r in found]


def _has_leg_split(garment: np.ndarray, g_top: int, g_h: int) -> float:
    """Fracción de filas bajas donde la prenda se separa en dos piernas
    (dos tramos con un hueco cerca del centro)."""
    split_rows = 0
    checked = 0
    for y in range(g_top + int(g_h * 0.6), g_top + g_h):
        x0, x1, width = _row_extent(garment, y)
        if width < 8:
            continue
        checked += 1
        row = garment[y, x0: x1 + 1].astype(np.int8)
        ch = np.diff(row)
        gaps = list(zip(np.flatnonzero(ch == -1) + 1, np.flatnonzero(ch == 1) + 1))
        for g0, g1 in gaps:
            centre = (g0 + g1) / 2 / len(row)
            if g1 - g0 >= 2 and 0.3 <= centre <= 0.7:
                split_rows += 1
                break
    return split_rows / max(1, checked)


def _describe(garment: np.ndarray, rgb: np.ndarray, skin_all: np.ndarray,
              known_face: Optional[Tuple[Optional[int]]] = None,
              raw: Optional[np.ndarray] = None,
              min_body_bottom: int = 0) -> Dict[str, Any]:
    """Clasifica UNA prenda (máscara) según su posición en el cuerpo."""
    h, w = skin_all.shape
    gys, gxs = np.nonzero(garment)
    g_top, g_bot = int(gys.min()), int(gys.max())
    gx0, gx1 = int(gxs.min()), int(gxs.max())
    g_h = g_bot - g_top + 1

    # Piel del cuerpo: solo la que toca la prenda o está justo sobre ella (cara)
    near = _ndi.binary_dilation(garment, iterations=4)
    skin_lab, n_skin = _ndi.label(skin_all)

    body_skin = np.zeros_like(skin_all)
    face_top = None
    if known_face is not None:
        face_top = known_face[0]
    if n_skin:
        touching = np.unique(skin_lab[near & skin_all])
        for lid in touching[touching > 0]:
            comp = skin_lab == lid
            if comp.sum() >= 6:
                body_skin |= comp
        # Cara: piel sobre la prenda, dentro de su ancho
        upper = skin_all.copy() if known_face is None else np.zeros_like(skin_all)
        upper[g_top:, :] = False
        span = max(4, (gx1 - gx0) // 2)
        upper[:, : max(0, gx0 - span // 2)] = False
        upper[:, min(w, gx1 + span // 2):] = False
        ul, un = _ndi.label(upper)
        if un:
            sizes = np.bincount(ul.ravel())
            sizes[0] = 0
            # Fondo color piel (pared beige, arena): enorme o tocando 2+ bordes
            border_ids = [set(np.unique(ul[0, :])), set(np.unique(ul[:, 0])),
                          set(np.unique(ul[:, -1]))]
            for cand in range(1, un + 1):
                if sum(cand in e for e in border_ids) >= 2 or sizes[cand] > 0.12 * h * w:
                    sizes[cand] = 0
            lid = int(np.argmax(sizes))
            if sizes[lid] >= max(12, 0.002 * h * w):
                face = ul == lid
                face_top = int(np.nonzero(face)[0].min())
                body_skin |= face

    # Pies / piernas visibles debajo o a través de la prenda
    low_zone = np.zeros_like(skin_all)
    low_zone[max(0, g_bot - g_h // 4):, max(0, gx0 - 6): min(w, gx1 + 7)] = True
    legs_visible = (skin_all & low_zone).sum() >= 8
    cut_at_bottom = g_bot >= h - 3 and not legs_visible

    head = face_top if face_top is not None else 0
    body_bottom = h - 1
    other_bottom = min_body_bottom  # otra prenda más abajo (p. ej. el pantalón bajo la blusa)
    if g_bot < h - 3:
        below = skin_all.copy()
        below[: g_bot, :] = False
        below[:, : max(0, gx0 - 10)] = False
        below[:, min(w, gx1 + 11):] = False
        bys = np.nonzero(below)[0]
        if bys.size:
            body_bottom = max(int(bys.max()), g_bot)
        else:
            body_bottom = max(g_bot, other_bottom) if other_bottom else body_bottom
        body_bottom = max(body_bottom, other_bottom)
    body_h = max(1, body_bottom - head)
    rel_top = (g_top - head) / body_h
    rel_bot = (g_bot - head) / body_h

    # Piernas separadas (pantalón): hueco vertical entre las piernas
    split_ratio = max(_has_leg_split(garment, g_top, g_h),
                      _has_leg_split(raw, g_top, g_h) if raw is not None else 0.0)

    # Abertura: piel dentro del contorno de la prenda en la mitad baja (vestido con tajo)
    hull_rows = np.zeros_like(garment)
    for y in range(g_top, g_bot + 1):
        x0, x1, width = _row_extent(garment, y)
        if width:
            hull_rows[y, x0: x1 + 1] = True
    slit = (skin_all & hull_rows & ~garment)[g_top + g_h // 2:].sum() >= 6

    # ---- Tipo de prenda -------------------------------------------------
    scores: Dict[str, float] = {}
    if split_ratio >= 0.25:
        if rel_top < 0.3:
            scores["conjunto"] = 3.0
        scores["pantalon"] = 3.5 if rel_bot >= 0.75 else 1.0
        scores["short"] = 3.5 if rel_bot < 0.62 else 0.5
        scores["pantalon_palazzo"] = 2.0 if rel_bot >= 0.75 else 0.2
    elif rel_top < 0.32 or face_top is None and g_top < h * 0.3:
        if cut_at_bottom:
            ratio = g_h / max(1, g_top - head) if face_top is not None else 0
            is_dress = ratio >= 3.4
        else:
            is_dress = rel_bot >= 0.6
        if is_dress:
            scores.update({"vestido": 4.0, "falda": 1.0, "blusa_envolvente": 0.6})
        else:
            scores.update({"camisa": 3.0, "polera": 2.6, "blusa_envolvente": 2.2,
                           "chaqueta": 1.8, "vestido": 0.8})
    else:
        scores.update({"falda": 4.0, "vestido": 1.2,
                       "pantalon": 0.8 if rel_bot > 0.75 else 0.3})
    ranked = sorted(scores, key=scores.get, reverse=True)
    prenda = ranked[0]

    # ---- Largo -----------------------------------------------------------
    if cut_at_bottom:
        largo = "largo" if prenda == "vestido" else "cadera"
    elif prenda in ("vestido", "falda"):
        largo = "largo" if rel_bot >= 0.86 else ("midi" if rel_bot >= 0.66 else "cadera")
    else:
        largo = ("crop" if rel_bot < 0.36 else "cintura" if rel_bot < 0.44
                 else "cadera" if rel_bot < 0.62 else "midi")

    # ---- Silueta (anchos de la prenda a la altura del busto, cintura, cadera, ruedo)
    def at(rel: float) -> float:
        y = head + rel * body_h
        return _band_width(garment, y - 2, y + 3)

    bust = _band_width(garment, g_top + g_h * 0.03, g_top + g_h * 0.10)
    waist = at(0.38) if prenda != "falda" else _band_width(garment, g_top, g_top + g_h * 0.08)
    hip = at(0.50)
    hem = _band_width(garment, g_bot - g_h * 0.08, g_bot - 1)
    ref = max(hip, bust, 1.0)
    if hem >= ref * 1.35:
        silueta = "evase"
    elif waist and waist <= ref * 0.86 and hem <= ref * 1.15:
        silueta = "ajustada"
    elif waist >= ref * 1.05 and hem >= ref * 1.1:
        silueta = "oversize"
    else:
        silueta = "recta"

    # ---- Mangas: piel de brazos a los costados de la prenda ------------------
    max_arm = max(4, int(0.18 * w))
    # Piel "sólida": sin motas sueltas de fondos con textura color piel
    arm_skin = _ndi.binary_opening(skin_all, structure=np.ones((3, 3)))

    def arm_beside(y: int, x_edge: int, step: int) -> bool:
        """Franja de piel angosta pegada a la prenda que termina antes del borde
        de la foto (un brazo). Si sigue hasta el borde es fondo color piel."""
        x = x_edge + step
        gap = 0
        while 0 <= x < w and not arm_skin[y, x] and gap < 3:
            x += step
            gap += 1
        run = 0
        while 0 <= x < w and arm_skin[y, x]:
            run += 1
            x += step
            if run > max_arm:
                return False
        return 3 <= run and 0 <= x < w

    # Filas con brazo al costado; solo cuentan tramos de varias filas seguidas
    # (un brazo es continuo; las motas del fondo no)
    scan_end = min(h, g_top + max(4, int(0.30 * body_h)))
    flags = []
    for y in range(g_top, scan_end):
        x0, x1, width = _row_extent(garment, y)
        flags.append(bool(width) and (arm_beside(y, x0, -1) or arm_beside(y, x1, 1)))
    min_run = max(3, int(0.015 * body_h))
    solid = [False] * len(flags)
    i = 0
    while i < len(flags):
        if flags[i]:
            j = i
            while j < len(flags) and flags[j]:
                j += 1
            if j - i >= min_run:
                for k in range(i, j):
                    solid[k] = True
            i = j
        else:
            i += 1
    shoulder_rows = max(1, int(0.16 * body_h))
    arm_share = sum(solid[:shoulder_rows]) / max(1, min(shoulder_rows, len(solid)))
    reach = max(4, scan_end - g_top)
    first_arm = next((g_top + k for k, v in enumerate(solid) if v), None)
    full_body_with_legs = split_ratio >= 0.25 and rel_top < 0.3
    if prenda in ("pantalon", "short", "pantalon_palazzo", "falda") and not full_body_with_legs:
        manga = "sin_mangas"
    elif arm_share >= 0.55 or (first_arm is not None and first_arm - g_top < 0.12 * reach):
        manga = "sin_mangas"
    elif first_arm is not None and first_arm - g_top < 0.55 * reach:
        manga = "corta"
    elif first_arm is not None:
        manga = "tres_cuartos"
    else:
        manga = "larga"

    componentes: List[str] = []
    if full_body_with_legs:
        # Una sola pieza desde los hombros con piernas: chaqueta y pantalón de la
        # misma tela (terno) o un enterito / jumpsuit (conjunto top + pantalón)
        if manga in ("larga", "tres_cuartos"):
            prenda, componentes = "terno", ["chaqueta", "pantalon"]
            ranked = ["terno", "conjunto", "pantalon"]
        else:
            prenda, componentes = "conjunto", ["polera" if manga == "corta" else "blusa_envolvente", "pantalon"]
            ranked = ["conjunto", "terno", "pantalon"]

    # ---- Escote: piel sobre la prenda (hombros/pecho descubiertos) ----------
    escote = "redondo"
    if prenda not in ("pantalon", "short", "pantalon_palazzo", "falda"):
        band0 = max(0, g_top - int(0.06 * body_h))
        cx0 = gx0 + (gx1 - gx0) // 4
        cx1 = gx1 - (gx1 - gx0) // 4
        chest = body_skin[band0:g_top + 1, cx0: cx1 + 1]
        bare = chest.mean() if chest.size else 0.0
        shoulders_bare = manga == "sin_mangas" and arm_share >= 0.7
        if face_top is not None and rel_top >= 0.15 and shoulders_bare and bare >= 0.25:
            escote = "corazon"        # strapless / corazón con tirantes finos
        elif face_top is not None and rel_top >= 0.13 and bare >= 0.3:
            escote = "v"
        elif face_top is not None and rel_top < 0.09:
            escote = "alto"

    confianza = 55
    confianza += 15 if face_top is not None else 0
    confianza += 10 if not cut_at_bottom else 0
    confianza += 8 if scores.get(ranked[0], 4.0) - scores.get(ranked[1], 0) >= 2 else 0
    confianza = int(min(92, confianza))

    # Vista del contorno detectado (para el paso de bosquejo)
    edge = garment & ~_ndi.binary_erosion(garment, iterations=1)
    preview = (rgb * 0.45 + 140).astype(np.uint8)
    preview[garment] = (preview[garment] * 0.5 + np.array([140, 59, 43]) * 0.5).astype(np.uint8)
    preview[_ndi.binary_dilation(edge)] = (30, 27, 24)
    buf = io.BytesIO()
    Image.fromarray(preview).save(buf, format="PNG")

    nombres = {
        "vestido": "un vestido", "falda": "una falda", "pantalon": "un pantalón",
        "short": "un short", "pantalon_palazzo": "un pantalón palazzo",
        "camisa": "una camisa o blusa", "polera": "una polera",
        "blusa_envolvente": "un top cruzado", "chaqueta": "una chaqueta",
        "conjunto": "un conjunto de dos piezas",
        "terno": "un terno (chaqueta y pantalón de la misma tela)",
    }
    largo_txt = {"largo": "largo hasta el tobillo", "midi": "largo midi (bajo la rodilla)",
                 "cadera": "corto", "cintura": "largo a la cintura", "crop": "corto (crop)"}
    detalles: List[str] = [largo_txt.get(largo, largo), f"silueta {silueta}"]
    if manga == "sin_mangas":
        detalles.append("sin mangas")
    else:
        detalles.append(f"manga {manga.replace('_', ' ')}")
    if escote == "corazon":
        detalles.append("escote corazón / strapless")
    if slit and prenda in ("vestido", "falda"):
        detalles.append("abertura en la falda")

    return {
        "prenda": prenda,
        "componentes": componentes,
        "alternativas_prenda": ranked[:3],
        "silueta": silueta,
        "escote": escote,
        "manga": manga,
        "largo_categoria": largo,
        "tiene_abertura": bool(slit and prenda in ("vestido", "falda")),
        "resumen_foto": f"La foto parece mostrar {nombres.get(prenda, prenda)}: " + ", ".join(detalles) + ".",
        "confianza": confianza,
        "_contour_png": buf.getvalue(),
        "_debug": {
            "rel_top": round(rel_top, 3), "rel_bot": round(rel_bot, 3),
            "split": round(split_ratio, 2), "arm_share": round(arm_share, 2),
            "face": face_top is not None, "cut": cut_at_bottom,
            "widths": [round(v, 1) for v in (bust, waist, hip, hem)],
        },
        "_face_top": face_top,
        "_color": _rgb2lab(rgb[garment].reshape(-1, 1, 3) / 255.0).reshape(-1, 3).mean(axis=0).tolist(),
        "_rel_bot": rel_bot,
        "_top": g_top,
        "_scores": scores,
    }


def analyze_garment_photo(image: Image.Image) -> Optional[Dict[str, Any]]:
    """Analiza una foto de una persona con la prenda. Devuelve None si no logra
    aislar la prenda (entonces se usa el análisis de dibujos)."""
    if not HAS_PHOTO_DEPS:
        return None
    im = image.convert("RGB")
    im.thumbnail(WORK_SIZE)
    rgb = np.asarray(im, dtype=float)
    lab = _rgb2lab(rgb / 255.0)
    skin_all = _skin_mask(rgb)

    candidates = _segment_candidates(lab, skin_all)
    if not candidates:
        return None
    candidates.sort(key=lambda c: int(np.nonzero(c[0])[0].min()))
    lowest = max(int(np.nonzero(g)[0].max()) for g, _ in candidates)
    first = _describe(candidates[0][0], rgb, skin_all, raw=candidates[0][1],
                      min_body_bottom=lowest)
    infos = [first] + [
        _describe(g, rgb, skin_all, known_face=(first["_face_top"],), raw=r,
                  min_body_bottom=lowest)
        for g, r in candidates[1:]
    ]

    tops = ("camisa", "polera", "blusa_envolvente", "chaqueta")
    bottoms = ("falda", "pantalon", "short", "pantalon_palazzo")
    top = next((i for i in infos if i["prenda"] in tops), None)
    bottom = next((i for i in infos if i["prenda"] in bottoms), None)
    if top is not None and bottom is not None and top is not bottom:
        same_fabric = float(np.sqrt(((np.array(top["_color"]) - np.array(bottom["_color"])) ** 2).sum())) < 16
        if same_fabric and bottom["prenda"] in ("pantalon", "pantalon_palazzo") and top["_rel_bot"] >= 0.4:
            # Chaqueta y pantalón de la misma tela: terno
            result = dict(top)
            result.update({
                "prenda": "terno",
                "componentes": ["chaqueta", "pantalon"],
                "alternativas_prenda": ["terno", "chaqueta", "pantalon"],
                "silueta": "recta",
                "escote": "camisero",
                "resumen_foto": "La foto parece mostrar un terno: chaqueta y pantalón de la misma tela. "
                                "Si lleva chaleco, agrégalo en las piezas del conjunto.",
            })
            return result
        # Dos prendas distintas (p. ej. blusa + pantalón): conjunto
        result = dict(bottom)
        result.update({
            "prenda": "conjunto",
            "componentes": [top["prenda"], bottom["prenda"]],
            "alternativas_prenda": ["conjunto", top["prenda"], bottom["prenda"]],
            "manga": top["manga"],
            "escote": top["escote"],
            "confianza": min(top["confianza"], bottom["confianza"]),
        })
        nombres = {"camisa": "camisa/blusa", "polera": "polera", "blusa_envolvente": "top cruzado",
                   "chaqueta": "chaqueta", "falda": "falda", "pantalon": "pantalón",
                   "short": "short", "pantalon_palazzo": "pantalón palazzo"}
        result["resumen_foto"] = (
            f"La foto parece mostrar dos prendas: {nombres[top['prenda']]} "
            f"({top['resumen_foto'].split(': ', 1)[1].rstrip('.')}) y {nombres[bottom['prenda']]} "
            f"({bottom['resumen_foto'].split(': ', 1)[1].rstrip('.')}). Se propone el conjunto."
        )
        return result
    # Una sola prenda: la que empieza más arriba (vestido, blusa, falda…)
    main = max(infos, key=lambda i: (i["prenda"] == "vestido", -i["_top"]))
    return main


