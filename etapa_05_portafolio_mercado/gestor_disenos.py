"""
Etapa 05: Gestión de portafolio de patrones, publicación a la venta y traspaso entre usuarios.
"""
import os
import json
from json import JSONDecodeError
from typing import List, Dict, Any
from etapa_01_nucleo.constantes import STANDARD_SIZES, DEFAULT_TECH_SKETCH

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(PROJECT_DIR, "datos", "costuras_portafolio.json")


def get_initial_designs() -> List[Dict[str, Any]]:
    """Diseños base iniciales para el mercado comunitario."""
    return [
        {
            "id": "pat-101",
            "titulo": "Blusa Lino Cuello Solapa",
            "autor": "Atelier Valparaíso",
            "es_propio": False,
            "en_venta": True,
            "precio": 14990,
            "moneda": "CLP",
            "prenda": "camisa",
            "talla_base": "M",
            "medidas": dict(STANDARD_SIZES["M"]),
            "margen_costura": 1.5,
            "bosquejo": dict(DEFAULT_TECH_SKETCH),
            "fecha": "2026-12-01",
            "codigo_traspaso": "BLU8841A",
            "descripcion": "Patrón optimizado para lino o popelina con pinza de busto y manga sastre.",
        },
        {
            "id": "pat-102",
            "titulo": "Vestido Verano Corte Evasé",
            "autor": "Camila Modista",
            "es_propio": False,
            "en_venta": True,
            "precio": 18990,
            "moneda": "CLP",
            "prenda": "vestido",
            "talla_base": "S",
            "medidas": {"pecho": 88.0, "cintura": 68.0, "cadera": 96.0, "espalda": 37.0, "largo_prenda": 98.0, "largo_manga": 22.0, "holgura": 4.0},
            "margen_costura": 1.5,
            "bosquejo": {**DEFAULT_TECH_SKETCH, "prenda": "vestido", "silueta": "evase", "escote": "v", "manga": "corta"},
            "fecha": "2026-12-04",
            "codigo_traspaso": "VES3920A",
            "descripcion": "Silueta fluida con caída en A y escote en V.",
        },
    ]


def load_portfolio() -> List[Dict[str, Any]]:
    """Carga los patrones guardados desde la carpeta `datos/`."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if os.path.exists(DB_PATH):
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
        except JSONDecodeError as exc:
            raise ValueError(f"El archivo local del portafolio no contiene JSON válido: {DB_PATH}") from exc
        if not isinstance(data, list):
            raise ValueError(f"El archivo local del portafolio debe contener una lista: {DB_PATH}")
        legacy_fixtures = {
            "pat-101": ("COST-BLUSA-8841", 14990, "BLU8841A"),
            "pat-102": ("COST-VEST-3920", 18990, "VES3920A"),
        }
        migrated = False
        for item in data:
            fixture = legacy_fixtures.get(item.get("id"))
            if fixture and item.get("codigo_traspaso") == fixture[0]:
                item["precio"] = fixture[1]
                item["moneda"] = "CLP"
                item["codigo_traspaso"] = fixture[2]
                migrated = True
        if migrated:
            save_portfolio(data)
        return data
    initial = get_initial_designs()
    save_portfolio(initial)
    return initial


def save_portfolio(designs: List[Dict[str, Any]]) -> None:
    """Guarda el catálogo de patrones en JSON."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(designs, f, ensure_ascii=False, indent=2)
