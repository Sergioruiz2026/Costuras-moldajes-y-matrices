"""
Etapa 03A: Cálculo paramétrico de piezas de moldería 2D a escala 1:1 en centímetros.
"""
import math
from typing import Dict, Any, List, Tuple
from etapa_01_nucleo.constantes import (
    GARMENT_TYPES,
    PAPER_FORMATS,
    body_reference_cm,
    build_component_measurements,
    build_component_sketch,
    default_length_cm,
)


def compute_pattern_matrix(
    garment_type: str,
    measurements: Dict[str, float],
    seam_allowance: float,
    paper_id: str,
    tech_sketch: Dict[str, Any],
) -> Dict[str, Any]:
    """Calcula dimensiones en cm y distribuye las piezas en páginas Carta, Oficio o A4."""
    if garment_type in ("terno", "conjunto"):
        allowed_components = set(GARMENT_TYPES) - {"terno", "conjunto"}
        defaults = (
            ["chaqueta", "pantalon"]
            if garment_type == "terno"
            else ["blusa_envolvente", "pantalon_palazzo"]
        )
        components = [
            component
            for component in tech_sketch.get("componentes", defaults)
            if component in allowed_components
        ]
        if not components:
            components = defaults

        combined_pieces: List[Dict[str, Any]] = []
        y_offset = 0.0
        max_bottom = 0.0
        for component in components:
            component_sketch = build_component_sketch(tech_sketch, component)
            component_matrix = compute_pattern_matrix(
                component,
                build_component_measurements(measurements, tech_sketch, component),
                seam_allowance,
                paper_id,
                component_sketch,
            )
            for piece in component_matrix["pieces"]:
                positioned = dict(piece)
                positioned["id"] = f"{component}-{piece['id']}"
                positioned["nombre"] = (
                    f"{GARMENT_TYPES[component]['nombre'].upper()} · {piece['nombre']}"
                )
                positioned["y_cm"] = round(piece["y_cm"] + y_offset, 2)
                combined_pieces.append(positioned)
                max_bottom = max(
                    max_bottom,
                    positioned["y_cm"] + positioned["total_height_cm"],
                )
            y_offset = max_bottom + 1.0

        master_width_cm = max(
            [60.0]
            + [piece["x_cm"] + piece["total_width_cm"] + 3.0 for piece in combined_pieces]
        )
        master_height_cm = max(
            [70.0]
            + [piece["y_cm"] + piece["total_height_cm"] + 3.0 for piece in combined_pieces]
        )
        paper = PAPER_FORMATS[paper_id]
        overlap_cm = 1.0
        cols = max(1, math.ceil((master_width_cm - overlap_cm) / (paper["printable_w"] - overlap_cm)))
        rows = max(1, math.ceil((master_height_cm - overlap_cm) / (paper["printable_h"] - overlap_cm)))
        return {
            "pieces": combined_pieces,
            "master_width_cm": master_width_cm,
            "master_height_cm": master_height_cm,
            "cols": cols,
            "rows": rows,
            "total_sheets": cols * rows,
            "paper": paper,
            "overlap_cm": overlap_cm,
            "components": components,
        }

    ease = measurements.get("holgura", 4.0)
    quarter_chest = (measurements["pecho"] + ease) / 4.0
    quarter_hip = (measurements["cadera"] + ease) / 4.0
    length = max(40.0, measurements["largo_prenda"])
    sleeve_len = max(18.0, measurements["largo_manga"])

    silueta = tech_sketch.get("silueta", "recta")
    escote = tech_sketch.get("escote", "camisero")
    manga = tech_sketch.get("manga", "larga")

    flare_extra = 7.5 if silueta == "evase" else (4.5 if silueta == "oversize" else (-1.5 if silueta == "ajustada" else 0.0))
    has_sleeves = manga != "sin_mangas"
    sleeve_puff = 1.68 if manga == "abullonada" else 1.42

    pieces: List[Dict[str, Any]] = []

    if garment_type in ("camisa", "chaqueta"):
        w_body = max(quarter_chest, quarter_hip + flare_extra) + (3.5 if silueta == "oversize" else 2.0)
        pieces.append({
            "id": "delantero",
            "nombre": "DELANTERO + COSTADILLO" if tech_sketch.get("corte_princesa") else "DELANTERO (x2)",
            "width_cm": round(w_body, 1),
            "height_cm": round(length, 1),
            "cut_qty": "Cortar 2 en tela",
            "type": "torso-front",
        })
        pieces.append({
            "id": "espalda",
            "nombre": "ESPALDA AL LOMO (x1)",
            "width_cm": round(w_body - 1.0, 1),
            "height_cm": round(length, 1),
            "cut_qty": "Cortar 1 al doblez",
            "type": "torso-back",
        })
        if has_sleeves:
            pieces.append({
                "id": "manga",
                "nombre": "MANGA ABULLONADA (x2)" if manga == "abullonada" else "MANGA SASTRE (x2)",
                "width_cm": round(quarter_chest * sleeve_puff, 1),
                "height_cm": round(sleeve_len, 1),
                "cut_qty": "Cortar 2 pares",
                "type": "sleeve",
            })
        if escote in ("camisero", "alto") or garment_type == "chaqueta":
            pieces.append({
                "id": "cuello",
                "nombre": "CUELLO Y PIE (x2)",
                "width_cm": round(measurements["pecho"] * 0.22 + 18.0, 1),
                "height_cm": 7.5 if escote == "alto" else 9.5,
                "cut_qty": "Cortar 2 + 1 entretela",
                "type": "collar",
            })
        if tech_sketch.get("tiene_bolsillos"):
            pieces.append({
                "id": "bolsillo",
                "nombre": "BOLSILLO PLASTRÓN (x2)",
                "width_cm": 13.5,
                "height_cm": 15.0,
                "cut_qty": "Cortar 2 en tela",
                "type": "pocket",
            })

    elif garment_type == "blusa_envolvente":
        wrap_width = quarter_chest + 14.0
        pieces.extend([
            {
                "id": "top-espalda",
                "nombre": "TOP CRUZADO · ESPALDA AL DOBLEZ",
                "width_cm": round(quarter_chest + 2.0, 1),
                "height_cm": round(length, 1),
                "cut_qty": "Cortar 1 al doblez",
                "type": "wrap-back",
            },
            {
                "id": "top-delantero-a",
                "nombre": "TOP CRUZADO · DELANTERO A",
                "width_cm": round(wrap_width, 1),
                "height_cm": round(length, 1),
                "cut_qty": "Cortar 1 en tela",
                "type": "wrap-front",
            },
            {
                "id": "top-delantero-b",
                "nombre": "TOP CRUZADO · DELANTERO B",
                "width_cm": round(wrap_width, 1),
                "height_cm": round(length, 1),
                "cut_qty": "Cortar 1 en espejo",
                "type": "wrap-front",
            },
        ])

    elif garment_type == "vestido":
        ref = body_reference_cm(measurements)
        largo_cat = tech_sketch.get("largo_categoria", "cadera")
        if tech_sketch.get("largo_vestido_cm"):
            h_dress = float(tech_sketch["largo_vestido_cm"])
        elif largo_cat in ("midi", "largo"):
            h_dress = default_length_cm(measurements, "vestido", largo_cat)
        else:
            h_dress = max(82.0, length + 26.0)
        strapless = escote == "corazon"
        top_drop = 10.0 if strapless else 0.0   # el cuerpo strapless parte bajo el hombro
        h_piece = h_dress - top_drop
        waist_frac = max(0.15, min(0.6, (ref["talle"] - top_drop) / max(1.0, h_piece)))
        hip_frac = max(waist_frac + 0.05, min(0.8, (ref["talle"] + 20.0 - top_drop) / max(1.0, h_piece)))
        hem_extra = {"evase": 12.0, "oversize": 7.0, "recta": 3.0, "ajustada": 1.0}.get(silueta, 3.0)
        if largo_cat == "cadera" and not tech_sketch.get("largo_vestido_cm"):
            hem_extra = 6.0 + flare_extra   # vestido corto: mismo ancho de ruedo que antes
        w_dress = max(quarter_chest, quarter_hip + hem_extra)
        hip_w_frac = min(1.0, (quarter_hip + 1.0) / w_dress)
        quarter_waist = (measurements["cintura"] + ease) / 4.0
        chest_w_frac = min(1.0, (quarter_chest + 0.5) / w_dress)
        waist_w_frac = min(1.0, (quarter_waist + (1.0 if silueta == "ajustada" else 3.0)) / w_dress)
        slit_note = " · MARCAR ABERTURA" if tech_sketch.get("tiene_abertura") else ""
        common = {"waist_frac": round(waist_frac, 3), "hip_frac": round(hip_frac, 3),
                  "hip_w_frac": round(hip_w_frac, 3), "chest_w_frac": round(chest_w_frac, 3),
                  "waist_w_frac": round(waist_w_frac, 3), "strapless": strapless}
        pieces.append({
            "id": "vestido-del",
            "nombre": "VESTIDO DELANTERO" + slit_note,
            "width_cm": round(w_dress, 1),
            "height_cm": round(h_piece, 1),
            "cut_qty": "Cortar 1 al lomo",
            "type": "dress-front",
            **common,
        })
        pieces.append({
            "id": "vestido-esp",
            "nombre": "CUERPO ESPALDA (x2)",
            "width_cm": round(w_dress - 1.0, 1),
            "height_cm": round(h_piece, 1),
            "cut_qty": "Cortar 2 (cierre centro)",
            "type": "dress-back",
            **common,
        })
        if strapless:
            pieces.append({
                "id": "tirantes",
                "nombre": "TIRANTES (x2)",
                "width_cm": 4.0,
                "height_cm": 40.0,
                "cut_qty": "Cortar 2 al hilo (ajustar largo en prueba)",
                "type": "strap",
            })
        if has_sleeves:
            pieces.append({
                "id": "manga-vestido",
                "nombre": "MANGA VESTIDO (x2)",
                "width_cm": round(quarter_chest * sleeve_puff, 1),
                "height_cm": round(sleeve_len, 1),
                "cut_qty": "Cortar 2 en tela",
                "type": "sleeve",
            })

    elif garment_type in ("pantalon", "short", "pantalon_palazzo"):
        if garment_type == "pantalon_palazzo":
            leg_len = max(
                90.0,
                measurements.get(
                    "largo_exterior_pantalon",
                    measurements.get("entrepierna", 78.0) + 25.0,
                ),
            )
            front_w = quarter_hip + 14.0
            back_w = quarter_hip + 16.0
            front_type, back_type = "palazzo-front", "palazzo-back"
            front_name, back_name = "PANTALÓN PALAZZO DELANTERO (x2)", "PANTALÓN PALAZZO TRASERO (x2)"
        elif garment_type == "short":
            leg_len = max(30.0, length)
            front_w = quarter_hip + 5.5
            back_w = quarter_hip + 8.5
            front_type, back_type = "pant-front", "pant-back"
            front_name, back_name = "PIERNA DELANTERA (x2)", "PIERNA TRASERA (x2)"
        else:
            leg_len = max(90.0, length + 32.0)
            front_w = quarter_hip + 5.5 + (4.0 if silueta == "oversize" else 0.0)
            back_w = quarter_hip + 8.5 + (4.0 if silueta == "oversize" else 0.0)
            front_type, back_type = "pant-front", "pant-back"
            front_name, back_name = "PIERNA DELANTERA (x2)", "PIERNA TRASERA (x2)"
        pieces.append({
            "id": "pant-del",
            "nombre": front_name,
            "width_cm": round(front_w, 1),
            "height_cm": round(leg_len, 1),
            "cut_qty": "Cortar 2 en tela",
            "type": front_type,
        })
        pieces.append({
            "id": "pant-tras",
            "nombre": back_name,
            "width_cm": round(back_w, 1),
            "height_cm": round(leg_len, 1),
            "cut_qty": "Cortar 2 en tela",
            "type": back_type,
        })
        pieces.append({
            "id": "pretina",
            "nombre": "PRETINA ANATÓMICA",
            "width_cm": round(measurements["cintura"] + 6.0, 1),
            "height_cm": 9.0,
            "cut_qty": "Cortar 1 + entretela",
            "type": "waistband",
        })

    elif garment_type == "falda":
        largo_cat = tech_sketch.get("largo_categoria", "cadera")
        if tech_sketch.get("largo_falda_cm"):
            skirt_len = float(tech_sketch["largo_falda_cm"])
        elif largo_cat in ("midi", "largo"):
            skirt_len = default_length_cm(measurements, "falda", largo_cat)
        else:
            skirt_len = max(46.0, length - 4.0)
        panel_w = quarter_hip + 4.5 + flare_extra
        pieces.append({
            "id": "falda-del",
            "nombre": "FALDA DELANTERA",
            "width_cm": round(panel_w, 1),
            "height_cm": round(skirt_len, 1),
            "cut_qty": "Cortar 1 al doblez",
            "type": "skirt-front",
        })
        pieces.append({
            "id": "falda-esp",
            "nombre": "FALDA ESPALDA (x2)",
            "width_cm": round(panel_w + 1.5, 1),
            "height_cm": round(skirt_len, 1),
            "cut_qty": "Cortar 2 (cierre atrás)",
            "type": "skirt-back",
        })
        pieces.append({
            "id": "pretina-falda",
            "nombre": "PRETINA RECTA",
            "width_cm": round(measurements["cintura"] + 5.0, 1),
            "height_cm": 8.5,
            "cut_qty": "Cortar 1 + entretela",
            "type": "waistband",
        })
    elif garment_type in ("polera", "chaleco"):
        w_body = max(quarter_chest, quarter_hip + flare_extra) + 1.0
        pieces.extend([
            {"id": "delantero", "nombre": "DELANTERO (x1)", "width_cm": round(w_body, 1), "height_cm": round(length, 1), "cut_qty": "Cortar 1", "type": "torso-front"},
            {"id": "espalda", "nombre": "ESPALDA (x1)", "width_cm": round(w_body, 1), "height_cm": round(length, 1), "cut_qty": "Cortar 1 al doblez", "type": "torso-back"},
        ])
        if has_sleeves:
            pieces.append({"id": "manga", "nombre": "MANGA (x2)", "width_cm": round(quarter_chest * sleeve_puff, 1), "height_cm": round(sleeve_len, 1), "cut_qty": "Cortar 2", "type": "sleeve"})
    elif garment_type == "delantal":
        pieces.extend([
            {"id": "delantal", "nombre": "DELANTAL (x1)", "width_cm": round(max(quarter_hip, 48.0), 1), "height_cm": round(length, 1), "cut_qty": "Cortar 1", "type": "skirt-front"},
            {"id": "bolsillo", "nombre": "BOLSILLO (x1)", "width_cm": 22.0, "height_cm": 18.0, "cut_qty": "Cortar 1", "type": "pocket"},
        ])
    elif garment_type == "bolso":
        pieces.extend([
            {"id": "bolso-panel", "nombre": "PANEL DEL BOLSO (x2)", "width_cm": 36.0, "height_cm": 40.0, "cut_qty": "Cortar 2", "type": "pocket"},
            {"id": "bolso-fuelle", "nombre": "FUELLE (x1)", "width_cm": 12.0, "height_cm": 112.0, "cut_qty": "Cortar 1", "type": "waistband"},
            {"id": "bolso-asas", "nombre": "ASAS (x2)", "width_cm": 8.0, "height_cm": 60.0, "cut_qty": "Cortar 2", "type": "waistband"},
        ])

    cursor_x, cursor_y, row_max_h = 3.0, 3.0, 0.0
    max_row_width = 96.0
    positioned_pieces: List[Dict[str, Any]] = []

    for p in pieces:
        total_w = p["width_cm"] + seam_allowance * 2.0
        total_h = p["height_cm"] + seam_allowance * 2.0
        if cursor_x + total_w > max_row_width and cursor_x > 3.0:
            cursor_x = 3.0
            cursor_y += row_max_h + 4.0
            row_max_h = 0.0
        positioned_pieces.append({
            **p,
            "x_cm": round(cursor_x, 2),
            "y_cm": round(cursor_y, 2),
            "total_width_cm": round(total_w, 1),
            "total_height_cm": round(total_h, 1),
        })
        cursor_x += total_w + 4.0
        row_max_h = max(row_max_h, total_h)

    master_width_cm = max([60.0] + [p["x_cm"] + p["total_width_cm"] + 3.0 for p in positioned_pieces])
    master_height_cm = max([70.0] + [p["y_cm"] + p["total_height_cm"] + 3.0 for p in positioned_pieces])

    paper = PAPER_FORMATS[paper_id]
    overlap_cm = 1.0
    step_w = paper["printable_w"] - overlap_cm
    step_h = paper["printable_h"] - overlap_cm
    cols = max(1, math.ceil((master_width_cm - overlap_cm) / step_w))
    rows = max(1, math.ceil((master_height_cm - overlap_cm) / step_h))

    return {
        "pieces": positioned_pieces,
        "master_width_cm": master_width_cm,
        "master_height_cm": master_height_cm,
        "cols": cols,
        "rows": rows,
        "total_sheets": cols * rows,
        "paper": paper,
        "overlap_cm": overlap_cm,
    }


def get_piece_polygon_points_cm(piece: Dict[str, Any], tech_sketch: Dict[str, Any]) -> List[Tuple[float, float]]:
    """Devuelve las coordenadas (x, y) en cm del contorno de corte de cada pieza."""
    w, h = piece["width_cm"], piece["height_cm"]
    ptype = piece["type"]
    silueta = tech_sketch.get("silueta", "recta")
    escote = tech_sketch.get("escote", "camisero")
    manga = tech_sketch.get("manga", "larga")

    if ptype in ("torso-front", "torso-back"):
        neck_w = w * 0.28
        neck_d = h * 0.05 if ptype == "torso-back" else (h * 0.24 if escote == "v" else (h * 0.07 if escote == "alto" else h * 0.13))
        waist_indent = w * 0.11 if silueta == "ajustada" else (w * 0.02 if silueta == "oversize" else w * 0.06)
        return [(0.0, neck_d), (neck_w * 0.5, neck_d * 0.65), (neck_w, 0.0), (w * 0.86, h * 0.05), (w * 0.82, h * 0.24), (w, h * 0.34), (w - waist_indent, h * 0.62), (w, h), (0.0, h)]
    elif ptype == "sleeve":
        cap_h = h * 0.34 if manga == "abullonada" else h * 0.25
        cuff_inset = w * 0.24 if manga == "abullonada" else w * 0.16
        cap_segments = 24
        cap_points = []
        for step in range(cap_segments + 1):
            angle = math.pi + math.pi * step / cap_segments
            cap_points.append(
                (
                    w * (1.0 + math.cos(angle)) / 2.0,
                    cap_h * (1.0 + math.sin(angle)),
                )
            )
        return cap_points + [(w - cuff_inset, h), (cuff_inset, h)]
    elif ptype in ("dress-front", "dress-back"):
        waist_y = h * piece.get("waist_frac", 0.38)
        waist_w = w * piece.get("waist_w_frac", 0.66 if silueta == "ajustada" else 0.74)
        chest_w = w * piece.get("chest_w_frac", 0.82)
        hip_pt = []
        if "hip_frac" in piece:
            hip_pt = [(w * piece.get("hip_w_frac", 0.9), h * piece["hip_frac"])]
        if piece.get("strapless"):
            # Cuerpo strapless / escote corazón: parte en el busto, sin hombros
            if ptype == "dress-front":
                top = [(0.0, h * 0.045), (w * 0.2, h * 0.012), (w * 0.42, 0.0),
                       (w * 0.62, h * 0.01), (chest_w, h * 0.03)]
            else:
                top = [(0.0, h * 0.05), (chest_w, h * 0.03)]
            return top + [(waist_w, waist_y)] + hip_pt + [(w, h), (0.0, h)]
        neck_w = w * 0.24
        neck_d = h * 0.03 if ptype == "dress-back" else (h * 0.16 if escote == "v" else h * 0.09)
        armhole_y = min(h * 0.22, waist_y * 0.58)
        return [(0.0, neck_d), (neck_w, 0.0), (w * 0.74, h * 0.03), (chest_w, armhole_y),
                (waist_w, waist_y)] + hip_pt + [(w, h), (0.0, h)]
    elif ptype == "strap":
        return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
    elif ptype in ("pant-front", "pant-back", "palazzo-front", "palazzo-back"):
        crotch_y = h * 0.28
        is_back = ptype in ("pant-back", "palazzo-back")
        is_palazzo = ptype in ("palazzo-front", "palazzo-back")
        crotch_out = w * (0.25 if is_back else 0.18) if is_palazzo else (w * 0.24 if is_back else w * 0.16)
        hem_inset = w * 0.035 if is_palazzo else (w * 0.06 if silueta == "oversize" else w * 0.14)
        return [(crotch_out * 0.4, 0.0), (w - crotch_out, 0.0), (w - crotch_out, crotch_y * 0.75), (w, crotch_y), (w - hem_inset, h), (hem_inset, h), (0.0, crotch_y)]
    elif ptype == "wrap-back":
        neck_w = w * 0.25
        return [
            (0.0, h * 0.12), (neck_w, 0.0), (w * 0.78, h * 0.02),
            (w, h * 0.16), (w * 0.9, h * 0.58), (w, h),
            (0.0, h), (w * 0.1, h * 0.58),
        ]
    elif ptype == "wrap-front":
        neck_w = w * 0.25
        return [
            (0.0, h * 0.12), (neck_w, 0.0), (w * 0.82, h * 0.03),
            (w, h * 0.14), (w, h * 0.58), (w * 0.48, h),
            (w * 0.08, h * 0.75), (w * 0.48, h * 0.46),
        ]
    elif ptype in ("skirt-front", "skirt-back"):
        waist_w = w * 0.68 if silueta == "evase" else w * 0.82
        return [(0.0, 0.0), (waist_w, 0.0), (w * 0.92, h * 0.32), (w, h), (0.0, h)]
    elif ptype == "pocket":
        return [(0.0, 0.0), (w, 0.0), (w, h * 0.82), (w * 0.5, h), (0.0, h * 0.82)]
    return [(0.0, h * 0.15), (w * 0.5, 0.0), (w, h * 0.15), (w, h), (w * 0.5, h * 0.85), (0.0, h)]
