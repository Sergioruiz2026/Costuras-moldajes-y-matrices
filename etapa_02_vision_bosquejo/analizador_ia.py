"""
Etapa 02D: Reconocimiento de prendas con IA (modelo de visión Claude).

Sirve para cualquier imagen: fotos, dibujos, catálogos, ternos, disfraces,
conjuntos… El modelo describe la prenda usando SOLO las opciones que el
sistema sabe convertir en molde (tipos de prenda, siluetas, escotes, mangas,
largos), y todo lo que devuelve se valida antes de usarlo.

Se activa con una clave de API de Anthropic:
  · archivo .streamlit/secrets.toml →  ANTHROPIC_API_KEY = "sk-ant-..."
  · o variable de entorno ANTHROPIC_API_KEY
Sin clave, o si la llamada falla, la página usa el análisis local.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
from typing import Any, Dict, List, Optional

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"
TIMEOUT_S = 60

PRENDAS = [
    "polera", "camisa", "blusa_envolvente", "vestido", "falda", "pantalon",
    "pantalon_palazzo", "short", "chaleco", "delantal", "bolso", "chaqueta",
    "terno", "conjunto",
]
PIEZAS = [p for p in PRENDAS if p not in ("terno", "conjunto")]
SILUETAS = ["ajustada", "recta", "evase", "oversize"]
ESCOTES = ["redondo", "v", "camisero", "alto", "halter", "corazon"]
MANGAS = ["sin_mangas", "corta", "tres_cuartos", "larga", "abullonada"]
LARGOS = ["crop", "cintura", "cadera", "midi", "largo"]

SYNONYMS = {
    "evasé": "evase", "corazón": "corazon", "strapless": "corazon", "3/4": "tres_cuartos",
    "pantalón": "pantalon", "jeans": "pantalon", "pantalones": "pantalon",
    "palazzo": "pantalon_palazzo", "traje": "terno", "traje_completo": "terno",
    "saco": "chaqueta", "blazer": "chaqueta", "chamarra": "chaqueta", "abrigo": "chaqueta",
    "blusa": "camisa", "camisa_/_blusa": "camisa", "remera": "polera", "camiseta": "polera",
    "polo": "polera", "top": "blusa_envolvente", "top_cruzado": "blusa_envolvente",
    "pollera": "falda", "faldón": "falda", "shorts": "short", "bermuda": "short",
    "enterito": "conjunto", "jumpsuit": "conjunto", "disfraz": "conjunto",
    "mandil": "delantal", "cartera": "bolso", "chaleco_sastre": "chaleco",
}

PROMPT = f"""Eres patronista experta. Analiza la prenda o el atuendo de la imagen
(puede ser una foto, un dibujo, un figurín o un disfraz) para generar su molde.

Responde SOLO con un objeto JSON, sin texto antes ni después, con estas claves:
- "prenda": una de {PRENDAS}.
   · Usa "terno" para traje de chaqueta + pantalón (con o sin chaleco).
   · Usa "conjunto" cuando haya 2 o más prendas distintas (por ejemplo un disfraz
     con blusa, falda y chaleco, o un top con pantalón).
   · Si es una sola prenda, el tipo más parecido de la lista.
- "componentes": lista de piezas de {PIEZAS} (solo si prenda es "terno" o
  "conjunto"; para terno solo "chaqueta", "pantalon" y "chaleco"; si no, lista vacía).
   Para un disfraz, descompónlo en las prendas de la lista que mejor lo construyan.
- "silueta": una de {SILUETAS}
- "escote": una de {ESCOTES} ("corazon" = strapless o escote corazón)
- "manga": una de {MANGAS}
- "largo_categoria": una de {LARGOS} (para vestido o falda: "cadera" = corto
  sobre la rodilla, "midi" = bajo la rodilla, "largo" = al tobillo)
- "tiene_botones", "tiene_cierre", "tiene_bolsillos", "tiene_pinzas",
  "corte_princesa", "tiene_pliegues", "tiene_abertura": true o false
- "alternativas": hasta 2 tipos de "prenda" alternativos de la lista
- "accesorios_sin_molde": lista corta (en español) de elementos que no tienen molde
  en el sistema (capa, sombrero, alas, cola, guantes, cinturón, máscara…)
- "descripcion": 1 o 2 frases en español describiendo la prenda tal como se ve
  (tipo, largo, silueta, detalles como corsé, abertura, solapas, encajes)
- "confianza": número de 0 a 100
Si la imagen no muestra ropa, usa "prenda": "conjunto", "componentes": [] y
"confianza": 0."""


def get_api_key(secrets: Optional[Any] = None) -> Optional[str]:
    """Clave desde st.secrets (si se pasa) o variable de entorno."""
    key = None
    if secrets is not None:
        try:
            key = secrets.get("ANTHROPIC_API_KEY")
        except Exception:
            key = None
    key = key or os.environ.get("ANTHROPIC_API_KEY")
    return key.strip() if key and key.strip() else None


def _image_payload(image_bytes: bytes) -> Dict[str, str]:
    """JPEG de máx. 1280 px para la API (menos datos, misma información)."""
    from PIL import Image

    with Image.open(io.BytesIO(image_bytes)) as im:
        im = im.convert("RGB")
        im.thumbnail((1280, 1280))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
    return {"type": "base64", "media_type": "image/jpeg",
            "data": base64.b64encode(buf.getvalue()).decode("ascii")}


def _extract_json(text: str) -> Dict[str, Any]:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("La IA no devolvió un JSON.")
    return json.loads(match.group(0))


def _pick(value: Any, allowed: List[str], default: str) -> str:
    value = str(value or "").strip().lower().replace(" ", "_")
    value = SYNONYMS.get(value, value)
    return value if value in allowed else default


def normalize_ai_result(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Valida la respuesta de la IA contra las opciones del sistema."""
    prenda = _pick(raw.get("prenda"), PRENDAS, "conjunto")
    comps = [_pick(c, PIEZAS, "") for c in (raw.get("componentes") or [])]
    comps = [c for c in dict.fromkeys(comps) if c]
    if prenda == "terno":
        comps = [c for c in comps if c in ("chaqueta", "pantalon", "chaleco")] or ["chaqueta", "pantalon"]
    elif prenda == "conjunto":
        if len(comps) == 1:
            prenda, comps = comps[0], []
        elif not comps:
            comps = ["blusa_envolvente", "pantalon_palazzo"]
    else:
        comps = []
    alternativas = [_pick(a, PRENDAS, "") for a in (raw.get("alternativas") or [])]
    alternativas = [a for a in dict.fromkeys([prenda] + alternativas) if a][:3]
    accesorios = [str(a).strip() for a in (raw.get("accesorios_sin_molde") or []) if str(a).strip()][:6]
    try:
        confianza = int(float(raw.get("confianza", 70)))
    except (TypeError, ValueError):
        confianza = 70
    descripcion = str(raw.get("descripcion") or "").strip()
    if accesorios:
        descripcion += (" " if descripcion else "") + (
            "Sin molde en el sistema (hazlos aparte): " + ", ".join(accesorios) + "."
        )
    result = {
        "prenda": prenda,
        "componentes": comps,
        "alternativas_prenda": alternativas,
        "silueta": _pick(raw.get("silueta"), SILUETAS, "recta"),
        "escote": _pick(raw.get("escote"), ESCOTES, "redondo"),
        "manga": _pick(raw.get("manga"), MANGAS, "larga"),
        "largo_categoria": _pick(raw.get("largo_categoria"), LARGOS, "cadera"),
        "accesorios_sin_molde": accesorios,
        "resumen_ia": descripcion or "Prenda reconocida con IA.",
        "confianza": max(0, min(99, confianza)),
    }
    for flag in ("tiene_botones", "tiene_cierre", "tiene_bolsillos", "tiene_pinzas",
                 "corte_princesa", "tiene_pliegues", "tiene_abertura"):
        result[flag] = bool(raw.get(flag, False))
    if prenda in ("pantalon", "pantalon_palazzo", "short", "falda", "bolso", "delantal"):
        result["manga"] = "sin_mangas"
    return result


def analyze_with_ai(image_bytes: bytes, api_key: str,
                    model: Optional[str] = None,
                    post: Optional[Any] = None) -> Dict[str, Any]:
    """Envía la imagen a Claude y devuelve el análisis normalizado.
    `post` permite inyectar una función de envío (pruebas)."""
    if post is None:
        import requests
        post = requests.post
    body = {
        "model": model or os.environ.get("ANTHROPIC_MODEL", DEFAULT_MODEL),
        "max_tokens": 900,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image", "source": _image_payload(image_bytes)},
                {"type": "text", "text": PROMPT},
            ],
        }],
    }
    response = post(
        API_URL,
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json=body,
        timeout=TIMEOUT_S,
    )
    if getattr(response, "status_code", 200) != 200:
        try:
            detail = response.json().get("error", {}).get("message", "")
        except Exception:
            detail = ""
        raise RuntimeError(f"La IA respondió con error {response.status_code}. {detail}".strip())
    data = response.json()
    text = "".join(block.get("text", "") for block in data.get("content", [])
                   if block.get("type") == "text")
    return normalize_ai_result(_extract_json(text))
