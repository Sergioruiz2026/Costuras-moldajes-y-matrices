"""
Etapa 02A: Procesamiento de imagen o dibujo del usuario para inferir silueta,
escote, largo de mangas y detalles estructurales.
"""
import io
from typing import Dict, Any, List, Tuple, Optional
from etapa_01_nucleo.constantes import DEFAULT_TECH_SKETCH, GARMENT_TYPES
from etapa_02_vision_bosquejo.analizador_foto import (
    analyze_garment_photo,
    is_photo_with_background,
    shows_a_person,
)
from etapa_02_vision_bosquejo.analizador_ia import analyze_with_ai

try:
    import pymupdf
    from PIL import Image, ImageOps, ImageFilter
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


def prepare_uploaded_design_image(file_bytes: bytes, file_name: str) -> bytes:
    """Normaliza una imagen o la primera página de un PDF como PNG."""
    extension = file_name.lower().rsplit(".", 1)[-1] if "." in file_name else ""
    if extension == "pdf":
        document = None
        try:
            document = pymupdf.open(stream=file_bytes, filetype="pdf")
            if document.is_encrypted:
                raise ValueError("El PDF está protegido y no se puede analizar.")
            if len(document) == 0:
                raise ValueError("El PDF no contiene páginas para analizar.")
            page = document.load_page(0)
            return page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).tobytes("png")
        except (pymupdf.FileDataError, RuntimeError) as exc:
            raise ValueError("No se pudo leer el PDF adjunto.") from exc
        finally:
            if document is not None:
                document.close()

    if extension not in {"png", "jpg", "jpeg", "webp", "bmp"}:
        raise ValueError("Adjunta una imagen PNG, JPG, WEBP, BMP o un PDF.")
    try:
        with Image.open(io.BytesIO(file_bytes)) as image:
            normalized = io.BytesIO()
            image.convert("RGB").save(normalized, format="PNG")
            return normalized.getvalue()
    except (OSError, ValueError) as exc:
        raise ValueError("No se pudo leer la imagen adjunta.") from exc


def _rank_garment_candidates(
    aspect_ratio: float,
    top_width: float,
    middle_width: float,
    bottom_width: float,
    split_leg_ratio: float,
    preferred_garment: str,
    is_full_figure: bool = False,
) -> List[str]:
    """Ordena tipos de prenda por rasgos simples del contorno dibujado."""
    scores = {garment: 0.0 for garment in GARMENT_TYPES}
    flare_ratio = bottom_width / max(middle_width, 0.05)

    if aspect_ratio > 1.9:
        scores["vestido"] += 2.0
        scores["pantalon"] += 1.4
        scores["falda"] += 0.8
    elif aspect_ratio >= 1.4:
        scores["camisa"] += 1.2
        scores["chaqueta"] += 0.9
        scores["vestido"] += 0.7
    else:
        scores["camisa"] += 1.0
        scores["chaqueta"] += 0.8

    if flare_ratio >= 1.35:
        scores["falda"] += 2.5
        scores["vestido"] += 2.0
        scores["pantalon"] -= 0.5
    elif flare_ratio >= 1.15:
        scores["falda"] += 1.0
        scores["vestido"] += 1.0

    if aspect_ratio > 1.8 and flare_ratio < 1.15:
        scores["pantalon"] += 0.8
    if top_width > middle_width * 1.3:
        scores["camisa"] += 0.7
        scores["chaqueta"] += 0.7
    if split_leg_ratio >= 0.18:
        scores["pantalon"] += 4.0
    if is_full_figure:
        scores["conjunto"] += 8.5
        scores["terno"] += 5.0
    if preferred_garment in scores:
        scores[preferred_garment] += 0.25

    return sorted(scores, key=lambda garment: scores[garment], reverse=True)


def _trim_dark_screen_bars(image):
    """Crop long black phone/video bars without cropping the uploaded preview."""
    width, height = image.size
    probe_width = min(80, width)
    probe_height = max(80, round(height * probe_width / width))
    probe = image.convert("L").resize((probe_width, probe_height))

    def is_dark_row(row_index: int) -> bool:
        row = list(probe.crop((0, row_index, probe_width, row_index + 1)).getdata())
        return (
            sum(value < 90 for value in row) / len(row) >= 0.5
            and sum(row) / len(row) < 105
        )

    top = 0
    while top < probe_height * 0.4 and is_dark_row(top):
        top += 1
    bottom = 0
    while bottom < probe_height * 0.4 and is_dark_row(probe_height - bottom - 1):
        bottom += 1
    if top / probe_height < 0.08:
        top = 0
    if bottom / probe_height < 0.08:
        bottom = 0
    if top == 0 and bottom == 0:
        return image

    padding_px = max(2, round(height * 0.012))
    top_px = max(0, round(top * height / probe_height) + padding_px)
    bottom_px = max(0, round(bottom * height / probe_height) + padding_px)
    if height - top_px - bottom_px < height * 0.5:
        return image
    return image.crop((0, top_px, width, height - bottom_px))


def _sketch_from_photo(photo: Dict[str, Any], fallback_garment: str) -> Tuple[Dict[str, Any], Optional[bytes]]:
    """Convierte el resultado del análisis de foto en el bosquejo técnico."""
    prenda = photo["prenda"]
    silueta = photo["silueta"]
    detected = dict(DEFAULT_TECH_SKETCH)
    detected.update({
        "prenda": prenda,
        "alternativas_prenda": photo["alternativas_prenda"],
        "silueta": silueta,
        "escote": photo["escote"],
        "manga": photo["manga"] if prenda not in ("pantalon", "falda", "short", "pantalon_palazzo") else "sin_mangas",
        "largo_categoria": photo["largo_categoria"],
        "tiene_pinzas": prenda in ("vestido", "falda", "camisa", "pantalon") and silueta != "oversize",
        "corte_princesa": prenda == "vestido" and silueta in ("ajustada", "evase"),
        "tiene_botones": prenda in ("camisa", "chaqueta", "terno"),
        "tiene_cierre": prenda in ("vestido", "pantalon", "falda", "short", "pantalon_palazzo", "terno"),
        "tiene_bolsillos": prenda in ("pantalon", "chaqueta", "short", "terno"),
        "tiene_pliegues": prenda == "falda" and silueta == "evase",
        "tiene_abertura": photo.get("tiene_abertura", False),
        "componentes": photo.get("componentes", []),
        "resumen_analisis": photo["resumen_foto"] + " Revisa y corrige lo que no coincida.",
        "confianza": photo["confianza"],
        "origen_analisis": "foto",
    })
    return detected, photo.get("_contour_png")


def _sketch_from_ai(ai: Dict[str, Any]) -> Dict[str, Any]:
    detected = dict(DEFAULT_TECH_SKETCH)
    detected.update({k: v for k, v in ai.items() if k not in ("resumen_ia", "accesorios_sin_molde")})
    detected["accesorios_sin_molde"] = ai.get("accesorios_sin_molde", [])
    detected["resumen_analisis"] = ai["resumen_ia"] + " (Reconocido con IA: revisa y corrige si algo no coincide.)"
    detected["origen_analisis"] = "ia"
    return detected


def analyze_image_and_build_sketch(
    image_bytes: Optional[bytes],
    fallback_garment: str,
    api_key: Optional[str] = None,
) -> Tuple[Dict[str, Any], Optional[bytes]]:
    """Analiza una imagen o dibujo y extrae sus proporciones para el bosquejo técnico.
    Con `api_key` se usa primero el reconocimiento con IA (cualquier prenda,
    terno o disfraz); si falla o no hay clave, el análisis local."""
    ai_warning = None
    if image_bytes and api_key:
        try:
            ai = analyze_with_ai(image_bytes, api_key)
            if ai["confianza"] > 0:
                contour = None
                try:
                    with Image.open(io.BytesIO(image_bytes)) as src:
                        photo_img = _trim_dark_screen_bars(src.convert("RGB"))
                        if is_photo_with_background(photo_img) or shows_a_person(photo_img):
                            photo = analyze_garment_photo(photo_img)
                            contour = photo.get("_contour_png") if photo else None
                except Exception:
                    contour = None
                return _sketch_from_ai(ai), contour
            ai_warning = "La IA no encontró ropa en la imagen; se usó el análisis local."
        except Exception as exc:  # sin internet, clave inválida, límite de uso…
            ai_warning = f"No se pudo usar la IA ({exc}). Se usó el análisis local."
    sketch, contour = _analyze_locally(image_bytes, fallback_garment)
    if ai_warning:
        sketch["aviso_ia"] = ai_warning
    return sketch, contour


def _analyze_locally(
    image_bytes: Optional[bytes],
    fallback_garment: str,
) -> Tuple[Dict[str, Any], Optional[bytes]]:
    """Análisis sin IA: fotos con fondo por color y posición; dibujos por silueta."""
    if not image_bytes or not HAS_PIL:
        sketch = dict(DEFAULT_TECH_SKETCH)
        sketch["prenda"] = fallback_garment
        sketch["resumen_analisis"] = (
            "Bosquejo técnico armado según la tipología seleccionada. "
            "Puedes refinar silueta, escote o mangas manualmente."
        )
        return sketch, None

    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img = _trim_dark_screen_bars(img)

        # Fotos reales (persona con la prenda sobre un fondo con paisaje, tienda,
        # etc.): se reconoce la prenda por su color y su posición en el cuerpo.
        # Los dibujos y fotos de producto sobre fondo liso siguen el análisis de silueta.
        if is_photo_with_background(img) or shows_a_person(img):
            photo = analyze_garment_photo(img)
            if photo is not None:
                return _sketch_from_photo(photo, fallback_garment)

        img = img.convert("L")
        img_resized = ImageOps.contain(img, (240, 300))

        pixels = list(img_resized.getdata())
        mean_val = sum(pixels) / max(1, len(pixels))
        if mean_val > 127:
            binary = img_resized.point(lambda p: 255 if p < 210 else 0)
        else:
            binary = img_resized.point(lambda p: 255 if p > 60 else 0)

        contour_img = binary.filter(ImageFilter.FIND_EDGES)
        contour_rgb = ImageOps.invert(contour_img).convert("RGB")
        buf_contour = io.BytesIO()
        contour_rgb.save(buf_contour, format="PNG")
        contour_bytes = buf_contour.getvalue()

        bbox = binary.getbbox()
        if not bbox:
            sketch = dict(DEFAULT_TECH_SKETCH)
            sketch["prenda"] = fallback_garment
            return sketch, contour_bytes

        x0, y0, x1, y1 = bbox
        obj_w = max(1, x1 - x0)
        obj_h = max(1, y1 - y0)
        aspect_ratio = obj_h / obj_w

        def band_width_ratio(y_start_frac: float, y_end_frac: float) -> float:
            ys = int(y0 + obj_h * y_start_frac)
            ye = max(ys + 1, int(y0 + obj_h * y_end_frac))
            widths = []
            for y in range(ys, min(ye, y1)):
                row_xs = [x for x in range(x0, x1) if binary.getpixel((x, y)) > 0]
                if len(row_xs) >= 2:
                    widths.append(max(row_xs) - min(row_xs))
            return (sum(widths) / len(widths)) / obj_w if widths else 0.5

        top_w = band_width_ratio(0.08, 0.25)
        mid_w = band_width_ratio(0.38, 0.55)
        bot_w = band_width_ratio(0.75, 0.94)

        center_x = (x0 + x1) // 2
        lower_rows = range(int(y0 + obj_h * 0.55), y1)
        split_leg_rows = 0
        inspected_rows = 0
        for y in lower_rows:
            row_segments = 0
            foreground_pixels = 0
            in_segment = False
            for x in range(x0, x1):
                is_foreground = binary.getpixel((x, y)) > 0
                if is_foreground:
                    foreground_pixels += 1
                if is_foreground and not in_segment:
                    row_segments += 1
                in_segment = is_foreground
            row_density = foreground_pixels / obj_w
            if (
                row_segments >= 2
                and row_density >= 0.18
                and binary.getpixel((center_x, y)) == 0
            ):
                split_leg_rows += 1
            inspected_rows += 1
        split_leg_ratio = split_leg_rows / max(1, inspected_rows)

        neck_depth_pixels = 0
        for y in range(y0, int(y0 + obj_h * 0.30)):
            if binary.getpixel((center_x, y)) == 0:
                neck_depth_pixels += 1
            else:
                break
        neck_ratio = neck_depth_pixels / obj_h

        if bot_w > mid_w * 1.22:
            silueta = "evase"
        elif mid_w < top_w * 0.58 and bot_w <= mid_w * 1.15:
            silueta = "ajustada"
        elif mid_w > 0.78 and bot_w > 0.78:
            silueta = "oversize"
        else:
            silueta = "recta"

        if neck_ratio > 0.16:
            escote = "v"
        elif neck_ratio > 0.08:
            escote = "redondo"
        elif fallback_garment in ("camisa", "chaqueta"):
            escote = "camisero"
        else:
            escote = "alto"

        if top_w > mid_w * 1.45:
            manga = "larga"
        elif top_w > mid_w * 1.22:
            manga = "tres_cuartos"
        elif top_w > mid_w * 1.05:
            manga = "corta"
        else:
            manga = "sin_mangas"

        largo_cat = "largo" if aspect_ratio > 1.55 else ("midi" if aspect_ratio > 1.25 else ("crop" if aspect_ratio < 0.75 else "cadera"))
        is_full_figure = (
            aspect_ratio >= 1.2
            and split_leg_ratio >= 0.12
        )
        garment_candidates = _rank_garment_candidates(
            aspect_ratio,
            top_w,
            mid_w,
            bot_w,
            split_leg_ratio,
            fallback_garment,
            is_full_figure,
        )
        suggested_garment = garment_candidates[0]

        detected = {
            "prenda": suggested_garment,
            "alternativas_prenda": garment_candidates[:3],
            "silueta": silueta,
            "escote": escote,
            "manga": manga if suggested_garment not in ("pantalon", "falda") else "sin_mangas",
            "largo_categoria": largo_cat,
            "tiene_pinzas": silueta in ("ajustada", "recta"),
            "corte_princesa": suggested_garment in ("vestido", "chaqueta") and silueta == "evase",
            "tiene_botones": suggested_garment in ("camisa", "chaqueta"),
            "tiene_cierre": suggested_garment in ("vestido", "pantalon", "falda"),
            "tiene_bolsillos": suggested_garment in ("pantalon", "chaqueta", "camisa"),
            "tiene_pliegues": suggested_garment == "falda" and silueta == "evase",
            "componentes": (
                ["chaqueta", "pantalon"]
                if suggested_garment == "terno"
                else ["blusa_envolvente", "pantalon_palazzo"]
                if suggested_garment == "conjunto"
                else []
            ),
            "resumen_analisis": (
                "La imagen parece mostrar un traje completo. Proponemos chaqueta y pantalón; "
                "puedes agregar un chaleco o corregir las piezas."
                if suggested_garment == "terno"
                else "La imagen parece mostrar un conjunto de dos piezas. Proponemos top cruzado y pantalón palazzo; "
                "revisa las piezas y ajústalas si el diseño es distinto."
                if suggested_garment == "conjunto"
                else f"Por la forma del dibujo, parece {GARMENT_TYPES[suggested_garment]['nombre'].lower()}. "
                "Es una sugerencia visual: elige la alternativa que mejor represente tu idea."
            ),
            "confianza": 60,
        }
        return detected, contour_bytes

    except Exception as exc:
        sketch = dict(DEFAULT_TECH_SKETCH)
        sketch["prenda"] = fallback_garment
        sketch["resumen_analisis"] = f"Bosquejo técnico generado con plantilla base ({exc})."
        return sketch, None
