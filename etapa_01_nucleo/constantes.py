"""
Etapa 01: Constantes antropométricas, formatos de papel y estructura base de bosquejo.
"""
from typing import Dict, Any

GARMENT_TYPES: Dict[str, Dict[str, str]] = {
    "polera": {
        "nombre": "Polera",
        "icono": "👕",
        "descripcion": "Delantero, espalda y manga opcional.",
    },
    "camisa": {
        "nombre": "Camisa / Blusa",
        "icono": "👔",
        "descripcion": "Delantero, espalda, cuello camisero, mangas y bolsillos.",
    },
    "blusa_envolvente": {
        "nombre": "Top cruzado / blusa envolvente",
        "icono": "👚",
        "descripcion": "Top sin mangas con delanteros cruzados y bajo asimétrico.",
    },
    "vestido": {
        "nombre": "Vestido",
        "icono": "👗",
        "descripcion": "Corto, midi o largo; evasé, recto o ajustado; con o sin mangas, strapless y abertura.",
    },
    "pantalon": {
        "nombre": "Pantalón Recto",
        "icono": "👖",
        "descripcion": "Pierna delantera, pierna trasera, tiro anatómico y pretina.",
    },
    "pantalon_palazzo": {
        "nombre": "Pantalón Palazzo",
        "icono": "👖",
        "descripcion": "Pantalón de tiro alto con pierna amplia y caída recta.",
    },
    "falda": {
        "nombre": "Falda Evasé",
        "icono": "👘",
        "descripcion": "Panel delantero, espalda, pinzas/pliegues y pretina.",
    },
    "short": {
        "nombre": "Short",
        "icono": "🩳",
        "descripcion": "Piernas delanteras y traseras, pretina y tiro.",
    },
    "chaleco": {
        "nombre": "Chaleco",
        "icono": "🦺",
        "descripcion": "Delantero, espalda y vistas.",
    },
    "delantal": {
        "nombre": "Delantal",
        "icono": "🧵",
        "descripcion": "Delantero, tiras y bolsillos opcionales.",
    },
    "bolso": {
        "nombre": "Bolso",
        "icono": "👜",
        "descripcion": "Paneles, fuelle y asas.",
    },
    "chaqueta": {
        "nombre": "Chaqueta Sastre",
        "icono": "🧥",
        "descripcion": "Cuerpo estructurado, solapa, manga sastre y vistas.",
    },
    "terno": {
        "nombre": "Terno / traje completo",
        "icono": "🤵",
        "descripcion": "Conjunto de chaqueta y pantalón; chaleco opcional.",
    },
    "conjunto": {
        "nombre": "Conjunto personalizado",
        "icono": "🧵",
        "descripcion": "Combina varias prendas para generar una sola matriz.",
    },
}

STANDARD_SIZES: Dict[str, Dict[str, float]] = {
    "XS":  {"pecho": 84.0,  "cintura": 64.0,  "cadera": 90.0,  "espalda": 36.0, "hombro": 11.5, "brazo": 27.0, "entrepierna": 74.0, "largo_prenda": 60.0, "largo_manga": 56.0, "holgura": 4.0},
    "S":   {"pecho": 88.0,  "cintura": 68.0,  "cadera": 94.0,  "espalda": 37.0, "hombro": 12.0, "brazo": 28.0, "entrepierna": 76.0, "largo_prenda": 62.0, "largo_manga": 57.0, "holgura": 4.0},
    "M":   {"pecho": 94.0,  "cintura": 74.0,  "cadera": 100.0, "espalda": 39.0, "hombro": 12.5, "brazo": 30.0, "entrepierna": 78.0, "largo_prenda": 65.0, "largo_manga": 59.0, "holgura": 5.0},
    "L":   {"pecho": 100.0, "cintura": 80.0,  "cadera": 106.0, "espalda": 41.0, "hombro": 13.0, "brazo": 32.0, "entrepierna": 80.0, "largo_prenda": 68.0, "largo_manga": 60.0, "holgura": 5.0},
    "XL":  {"pecho": 108.0, "cintura": 88.0,  "cadera": 114.0, "espalda": 43.0, "hombro": 14.0, "brazo": 35.0, "entrepierna": 82.0, "largo_prenda": 71.0, "largo_manga": 61.0, "holgura": 6.0},
    "XXL": {"pecho": 116.0, "cintura": 96.0,  "cadera": 122.0, "espalda": 45.0, "hombro": 15.0, "brazo": 38.0, "entrepierna": 84.0, "largo_prenda": 74.0, "largo_manga": 62.0, "holgura": 6.0},
}

PAPER_FORMATS: Dict[str, Dict[str, Any]] = {
    "carta": {
        "id": "carta",
        "nombre": "Carta (Letter - 21.59 × 27.94 cm)",
        "width_cm": 21.59,
        "height_cm": 27.94,
        "printable_w": 19.5,
        "printable_h": 25.8,
    },
    "oficio": {
        "id": "oficio",
        "nombre": "Oficio (Legal - 21.59 × 35.56 cm)",
        "width_cm": 21.59,
        "height_cm": 33.02,
        "printable_w": 19.5,
        "printable_h": 30.9,
    },
    "a4": {
        "id": "a4",
        "nombre": "A4 Internacional (21.0 × 29.7 cm)",
        "width_cm": 21.0,
        "height_cm": 29.7,
        "printable_w": 19.0,
        "printable_h": 27.6,
    },
}

DEFAULT_TECH_SKETCH: Dict[str, Any] = {
    "prenda": "camisa",
    "silueta": "recta",          # ajustada | recta | evase | oversize
    "escote": "camisero",        # redondo | v | camisero | alto | halter
    "manga": "larga",            # sin_mangas | corta | tres_cuartos | larga | abullonada
    "largo_categoria": "cadera", # crop | cintura | cadera | midi | largo
    "tiene_pinzas": True,
    "corte_princesa": False,
    "tiene_botones": True,
    "tiene_cierre": False,
    "tiene_bolsillos": True,
    "tiene_pliegues": False,
    "resumen_analisis": "Silueta equilibrada lista para patronaje paramétrico.",
    "confianza": 94,
}

COMPONENT_SKETCH_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "polera": {"escote": "redondo", "manga": "corta", "tiene_botones": False, "tiene_cierre": False, "tiene_bolsillos": False},
    "camisa": {"escote": "camisero", "manga": "larga", "tiene_botones": True, "tiene_cierre": False, "tiene_bolsillos": True},
    "blusa_envolvente": {"escote": "v", "manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": False, "tiene_bolsillos": False},
    "vestido": {"escote": "redondo", "manga": "corta", "tiene_botones": False, "tiene_cierre": True, "tiene_bolsillos": False},
    "falda": {"manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": True, "tiene_bolsillos": True},
    "pantalon": {"manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": True, "tiene_bolsillos": True},
    "pantalon_palazzo": {"manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": True, "tiene_bolsillos": True},
    "short": {"manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": True, "tiene_bolsillos": True},
    "chaleco": {"escote": "v", "manga": "sin_mangas", "tiene_botones": True, "tiene_cierre": False, "tiene_bolsillos": True},
    "delantal": {"manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": False, "tiene_bolsillos": True},
    "bolso": {"manga": "sin_mangas", "tiene_botones": False, "tiene_cierre": True, "tiene_bolsillos": True},
    "chaqueta": {"escote": "camisero", "manga": "larga", "tiene_botones": True, "tiene_cierre": False, "tiene_bolsillos": True},
}


def build_component_sketch(base_sketch: Dict[str, Any], garment: str) -> Dict[str, Any]:
    """Return a component-specific sketch while retaining shared silhouette settings."""
    component = dict(base_sketch)
    component.update(COMPONENT_SKETCH_DEFAULTS.get(garment, {}))
    component["prenda"] = garment
    return component


def build_component_measurements(
    base_measurements: Dict[str, float],
    sketch: Dict[str, Any],
    garment: str,
) -> Dict[str, float]:
    """Apply user-confirmed component lengths to a shared measurement set."""
    measurements = dict(base_measurements)
    if garment == "blusa_envolvente" and sketch.get("largo_top_cm") is not None:
        measurements["largo_prenda"] = float(sketch["largo_top_cm"])
    if garment == "pantalon_palazzo" and sketch.get("largo_exterior_pantalon_cm") is not None:
        measurements["largo_exterior_pantalon"] = float(
            sketch["largo_exterior_pantalon_cm"]
        )
    return measurements


# ---------------------------------------------------------------------------
# Largos de vestido y falda según la categoría detectada o elegida
# ---------------------------------------------------------------------------

ESCOTE_LABELS: Dict[str, str] = {
    "redondo": "redondo",
    "v": "en V",
    "camisero": "camisero",
    "alto": "alto",
    "halter": "halter",
    "corazon": "corazón / strapless",
}

LENGTH_OPTIONS: Dict[str, str] = {
    "cadera": "Corto (sobre la rodilla)",
    "midi": "Midi (bajo la rodilla)",
    "largo": "Largo (al tobillo)",
}


def body_reference_cm(measurements: Dict[str, float]) -> Dict[str, float]:
    """Talle (hombro→cintura) y cintura→suelo estimados desde las medidas base."""
    talle = round(measurements.get("espalda", 39.0) * 1.08, 1)
    cintura_suelo = round(measurements.get("entrepierna", 78.0) + 26.0, 1)
    return {"talle": talle, "cintura_suelo": cintura_suelo}


def default_length_cm(
    measurements: Dict[str, float], garment: str, largo_cat: str
) -> float:
    """Largo sugerido de vestido (desde el hombro) o falda (desde la cintura)."""
    ref = body_reference_cm(measurements)
    if garment == "vestido":
        if largo_cat == "largo":
            return round(ref["talle"] + ref["cintura_suelo"] - 3.0, 1)
        if largo_cat == "midi":
            return round(ref["talle"] + ref["cintura_suelo"] * 0.70, 1)
        return round(max(82.0, measurements.get("largo_prenda", 65.0) + 26.0), 1)
    if garment == "falda":
        if largo_cat == "largo":
            return round(ref["cintura_suelo"] - 3.0, 1)
        if largo_cat == "midi":
            return round(ref["cintura_suelo"] * 0.70, 1)
        return round(max(46.0, measurements.get("largo_prenda", 65.0) - 4.0), 1)
    return round(measurements.get("largo_prenda", 65.0), 1)
