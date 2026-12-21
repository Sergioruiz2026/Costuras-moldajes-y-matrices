import io
import unittest
import xml.etree.ElementTree as ET

import pymupdf
from PIL import Image, ImageDraw

from etapa_01_nucleo.constantes import (
    DEFAULT_TECH_SKETCH,
    GARMENT_TYPES,
    PAPER_FORMATS,
    STANDARD_SIZES,
    build_component_measurements,
    build_component_sketch,
)
from etapa_02_vision_bosquejo.analizador_imagen import (
    _trim_dark_screen_bars,
    analyze_image_and_build_sketch,
)
from etapa_02_vision_bosquejo.render_bosquejo import render_flat_sketch_svg
from etapa_03_motor_matriz.exportador_impresion import (
    generate_printable_pdf_bytes,
    render_matrix_svg,
)
from etapa_03_motor_matriz.patronaje_2d import compute_pattern_matrix, get_piece_polygon_points_cm
from etapa_04_calculadora_insumos.presupuesto_materiales import calculate_materials
from app_asistente import _adapt_sketch_to_garment


class PatternMatrixTests(unittest.TestCase):
    def setUp(self):
        self.measurements = dict(STANDARD_SIZES["M"])
        self.sketch = {
            "silueta": "recta",
            "escote": "redondo",
            "manga": "larga",
            "tiene_bolsillos": False,
        }

    def test_torso_piece_widths_cover_half_body_circumference(self):
        matrix = compute_pattern_matrix(
            "polera", self.measurements, 1.0, "carta", self.sketch
        )
        torso_widths = [
            piece["width_cm"]
            for piece in matrix["pieces"]
            if piece["id"] in ("delantero", "espalda")
        ]
        self.assertEqual(len(torso_widths), 2)
        self.assertGreaterEqual(
            sum(torso_widths),
            (self.measurements["pecho"] + self.measurements["holgura"]) / 2,
        )
        for piece in matrix["pieces"]:
            self.assertGreater(piece["width_cm"], 0)
            self.assertGreater(piece["height_cm"], 0)
            self.assertAlmostEqual(
                piece["total_width_cm"], piece["width_cm"] + 2.0
            )

    def test_paper_dimensions_match_specification(self):
        self.assertEqual(
            (PAPER_FORMATS["oficio"]["width_cm"], PAPER_FORMATS["oficio"]["height_cm"]),
            (21.59, 33.02),
        )
        self.assertEqual(
            (PAPER_FORMATS["a4"]["width_cm"], PAPER_FORMATS["a4"]["height_cm"]),
            (21.0, 29.7),
        )

    def test_short_selection_renders_short_not_a_tshirt(self):
        svg = render_flat_sketch_svg({"prenda": "short", "silueta": "recta"})
        self.assertIn('aria-label="Bosquejo técnico de short"', svg)
        self.assertIn("FLAT SKETCH · SHORT", svg)
        self.assertIn("M 74,51 L 70,112", svg)
        self.assertNotIn("sleeve", svg)

    def test_every_gallery_garment_has_its_own_flat_sketch_shape(self):
        signatures = {
            "polera": "M 92,32 Q 110,48 128,32",
            "camisa": '<circle cx="110"',
            "blusa_envolvente": "M 92,31 L 78,39",
            "vestido": 'stroke="#8C3B2B" stroke-width="1.4"/>',
            "falda": "M 76,53",
            "pantalon": "M 74,44",
            "pantalon_palazzo": "M 74,47 L 146,47",
            "short": "M 74,51",
            "chaleco": "M 92,37 L 110,73",
            "delantal": "M 90,47 Q 110,60 130,47",
            "bolso": "M 82,66 L 82,43",
            "chaqueta": "M 92,32 L 83,52",
        }
        single_garments = set(GARMENT_TYPES) - {"terno", "conjunto"}
        for garment in single_garments:
            with self.subTest(garment=garment):
                sketch = dict(DEFAULT_TECH_SKETCH)
                _adapt_sketch_to_garment(sketch, garment)
                svg = render_flat_sketch_svg(sketch)
                self.assertIn(f'data-prenda="{garment}"', svg)
                self.assertIn(signatures[garment], svg)

    def test_composite_sketch_shows_all_selected_outfit_components(self):
        sketch = {
            "prenda": "terno",
            "componentes": ["chaqueta", "pantalon", "chaleco"],
        }
        svg = render_flat_sketch_svg(sketch)
        self.assertIn('data-prenda="terno"', svg)
        for label in ("CHAQUETA", "PANTAL", "CHALECO"):
            self.assertIn(label, svg)
        self.assertIn("Bosquejo del conjunto", svg)

    def test_terno_generates_one_matrix_with_separate_component_pieces(self):
        sketch = {
            **self.sketch,
            "prenda": "terno",
            "componentes": ["chaqueta", "pantalon", "chaleco"],
        }
        matrix = compute_pattern_matrix(
            "terno", self.measurements, 1.0, "carta", sketch
        )
        self.assertEqual(matrix["components"], sketch["componentes"])
        self.assertTrue(any(piece["id"].startswith("chaqueta-") for piece in matrix["pieces"]))
        self.assertTrue(any(piece["id"].startswith("pantalon-") for piece in matrix["pieces"]))
        self.assertTrue(any(piece["id"].startswith("chaleco-") for piece in matrix["pieces"]))
        jacket_bottom = max(
            piece["y_cm"] + piece["total_height_cm"]
            for piece in matrix["pieces"]
            if piece["id"].startswith("chaqueta-")
        )
        pants_top = min(
            piece["y_cm"]
            for piece in matrix["pieces"]
            if piece["id"].startswith("pantalon-")
        )
        self.assertGreaterEqual(pants_top, jacket_bottom)
        pdf = generate_printable_pdf_bytes("Terno", "M", 1.0, matrix, sketch)
        document = pymupdf.open(stream=pdf, filetype="pdf")
        pdf_text = " ".join(page.get_text() for page in document)
        self.assertIn("CHAQUETA SASTRE", pdf_text)
        self.assertIn("PANTALÓN RECTO", pdf_text)
        self.assertIn("CHALECO", pdf_text)
        document.close()

    def test_full_figure_with_split_legs_suggests_custom_outfit_components(self):
        image = Image.new("RGB", (240, 300), "white")
        draw = ImageDraw.Draw(image)
        draw.ellipse((108, 8, 132, 34), fill="black")
        draw.polygon(
            [(90, 38), (150, 38), (177, 55), (188, 83), (166, 91), (158, 77),
             (158, 151), (82, 151), (82, 77), (74, 91), (52, 83), (63, 55)],
            fill="black",
        )
        draw.polygon(
            [(82, 145), (158, 145), (151, 185), (140, 185), (138, 274),
             (124, 274), (120, 185), (116, 274), (102, 274), (100, 185), (89, 185)],
            fill="black",
        )
        image_buffer = io.BytesIO()
        image.save(image_buffer, format="PNG")

        sketch, _ = analyze_image_and_build_sketch(image_buffer.getvalue(), "pantalon")
        self.assertEqual(sketch["prenda"], "conjunto")
        self.assertEqual(sketch["componentes"], ["blusa_envolvente", "pantalon_palazzo"])

    def test_phone_screenshot_bars_are_removed_before_outfit_detection(self):
        image = Image.new("RGB", (240, 400), "black")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 80, 239, 319), fill="white")
        draw.ellipse((108, 88, 132, 112), fill="black")
        draw.polygon(
            [(90, 116), (150, 116), (177, 133), (188, 161), (166, 169),
             (158, 155), (158, 221), (82, 221), (82, 155), (74, 169),
             (52, 161), (63, 133)],
            fill="black",
        )
        draw.polygon(
            [(82, 215), (158, 215), (151, 251), (140, 251), (138, 305),
             (124, 305), (120, 251), (116, 305), (102, 305), (100, 251), (89, 251)],
            fill="black",
        )
        trimmed = _trim_dark_screen_bars(image)
        self.assertLess(trimmed.height, image.height)
        image_buffer = io.BytesIO()
        image.save(image_buffer, format="PNG")
        sketch, _ = analyze_image_and_build_sketch(image_buffer.getvalue(), "pantalon")
        self.assertEqual(sketch["prenda"], "conjunto")

    def test_custom_wrap_top_and_palazzo_make_one_printable_pattern_set(self):
        sketch = {
            **self.sketch,
            "prenda": "conjunto",
            "componentes": ["blusa_envolvente", "pantalon_palazzo"],
        }
        matrix = compute_pattern_matrix(
            "conjunto", self.measurements, 1.0, "carta", sketch
        )
        self.assertEqual(matrix["components"], sketch["componentes"])
        self.assertTrue(any("TOP CRUZADO" in p["nombre"] for p in matrix["pieces"]))
        self.assertTrue(any("PALAZZO" in p["nombre"] for p in matrix["pieces"]))
        pdf = generate_printable_pdf_bytes("Conjunto", "M", 1.0, matrix, sketch)
        document = pymupdf.open(stream=pdf, filetype="pdf")
        pdf_text = " ".join(page.get_text() for page in document)
        self.assertIn("TOP CRUZADO", pdf_text)
        self.assertIn("PALAZZO", pdf_text)
        document.close()

    def test_matrix_svg_wraps_piece_labels_to_fit_inside_each_piece(self):
        sketch = {
            **self.sketch,
            "prenda": "conjunto",
            "componentes": ["blusa_envolvente", "pantalon_palazzo"],
        }
        matrix = compute_pattern_matrix(
            "conjunto", self.measurements, 1.0, "carta", sketch
        )
        svg = render_matrix_svg(matrix, 1.0, sketch)
        root = ET.fromstring(svg)
        namespace = "{http://www.w3.org/2000/svg}"
        pieces = {piece["id"]: piece for piece in matrix["pieces"]}

        for label_group in root.findall(f".//{namespace}g[@data-piece-label]"):
            piece = pieces[label_group.attrib["data-piece-label"]]
            max_label_width = piece["width_cm"] * 5.4 * 0.65
            lines = label_group.findall(f"{namespace}text")
            self.assertTrue(lines)
            baselines = [float(line.attrib["y"]) for line in lines]
            self.assertTrue(
                all(later - earlier >= 12 for earlier, later in zip(baselines, baselines[1:]))
            )
            for line in lines:
                rendered_width = float(
                    line.attrib.get(
                        "textLength",
                        len(line.text or "") * float(line.attrib["font-size"]) * 0.62,
                    )
                )
                self.assertLessEqual(rendered_width, max_label_width + 1)

        front = next(piece for piece in matrix["pieces"] if piece["id"].endswith("top-delantero-a"))
        front_group = root.find(
            f".//{namespace}g[@data-piece-label='{front['id']}']"
        )
        self.assertGreater(len(front_group.findall(f"{namespace}text")), 3)
        self.assertIn("TOP CRUZADO", " ".join(
            line.text or "" for line in front_group.findall(f"{namespace}text")
        ))

    def test_confirmed_component_lengths_change_only_their_pattern_piece_lengths(self):
        sketch = {
            "prenda": "conjunto",
            "componentes": ["blusa_envolvente", "pantalon_palazzo"],
            "largo_top_cm": 72.0,
            "largo_exterior_pantalon_cm": 110.0,
        }
        matrix = compute_pattern_matrix(
            "conjunto", self.measurements, 1.0, "carta", sketch
        )
        top_back = next(piece for piece in matrix["pieces"] if "top-espalda" in piece["id"])
        palazzo_front = next(piece for piece in matrix["pieces"] if "palazzo-front" in piece["type"])
        self.assertEqual(top_back["height_cm"], 72.0)
        self.assertEqual(palazzo_front["height_cm"], 110.0)
        top_measurements = build_component_measurements(
            self.measurements, sketch, "blusa_envolvente"
        )
        pants_measurements = build_component_measurements(
            self.measurements, sketch, "pantalon_palazzo"
        )
        self.assertEqual(top_measurements["largo_prenda"], 72.0)
        self.assertEqual(pants_measurements["largo_exterior_pantalon"], 110.0)

    def test_pdf_preserves_scale_and_calibration_on_every_paper_size(self):
        expected_square = 5 * 72 / 2.54
        for paper_id, paper in PAPER_FORMATS.items():
            with self.subTest(paper=paper_id):
                matrix = compute_pattern_matrix(
                    "polera", self.measurements, 1.0, paper_id, self.sketch
                )
                data = generate_printable_pdf_bytes("Prueba", "M", 1.0, matrix, self.sketch)
                self.assertIsNotNone(data)
                document = pymupdf.open(stream=data, filetype="pdf")
                self.assertEqual(len(document), matrix["total_sheets"] + 2)
                first_pattern_page = document[1]
                expected_width = paper["width_cm"] * 72 / 2.54
                expected_height = paper["height_cm"] * 72 / 2.54
                self.assertAlmostEqual(first_pattern_page.rect.width, expected_width, places=2)
                self.assertAlmostEqual(first_pattern_page.rect.height, expected_height, places=2)
                calibration = [
                    drawing["rect"]
                    for drawing in first_pattern_page.get_drawings()
                    if abs(drawing["rect"].width - expected_square) < 0.1
                    and abs(drawing["rect"].height - expected_square) < 0.1
                ]
                self.assertTrue(calibration, "La primera hoja de moldes debe tener un cuadrado 5 × 5 cm.")
                self.assertIn("tamaño real", first_pattern_page.get_text())
                self.assertIn("Instrucciones de armado", document[-1].get_text())
                document.close()

    def test_material_estimate_supports_every_gallery_garment(self):
        prices = {
            "tela": 8000,
            "entretela": 3000,
            "boton": 200,
            "cierre": 1500,
            "hilo": 2500,
            "elastico": 900,
            "otros": 500,
        }
        garments = (
            "polera", "camisa", "blusa_envolvente", "vestido", "falda",
            "pantalon", "pantalon_palazzo", "short", "chaqueta", "chaleco",
            "delantal", "bolso",
            "terno", "conjunto",
        )
        for garment in garments:
            result = calculate_materials(
                garment, self.measurements, self.sketch, 150, 10, prices, 25
            )
            with self.subTest(garment=garment):
                self.assertGreater(result["total_fabric"], 0)
                self.assertGreater(result["total_cost"], 0)
                self.assertAlmostEqual(
                    result["suggested_sale_price"], result["total_cost"] * 1.25
                )

    def test_terno_budget_combines_each_selected_component(self):
        prices = {
            "tela": 8000, "entretela": 3000, "boton": 200,
            "cierre": 1500, "hilo": 2500, "elastico": 900, "otros": 0,
        }
        ensemble = {
            **self.sketch,
            "componentes": ["chaqueta", "pantalon", "chaleco"],
        }
        result = calculate_materials(
            "terno", self.measurements, ensemble, 150, 10, prices
        )
        individual = [
            calculate_materials(
                component,
                self.measurements,
                build_component_sketch(self.sketch, component),
                150,
                10,
                prices,
            )
            for component in ensemble["componentes"]
        ]
        self.assertEqual(result["componentes"], ensemble["componentes"])
        self.assertAlmostEqual(result["total_fabric"], sum(x["total_fabric"] for x in individual))
        self.assertAlmostEqual(result["total_cost"], sum(x["total_cost"] for x in individual))


def _photo_scene(kind: str) -> bytes:
    """Foto sintética: persona con piel sobre fondo de jardín y suelo de piedra."""
    import numpy as np
    from PIL import ImageFilter
    rng = np.random.default_rng(0)
    bg = (rng.random((400, 300, 3)) * 80 + np.array([60, 110, 70])).astype(np.uint8)
    image = Image.fromarray(bg).filter(ImageFilter.GaussianBlur(2))
    draw = ImageDraw.Draw(image)
    skin = (214, 160, 130)
    draw.rectangle((0, 330, 300, 400), fill=(190, 180, 165))
    draw.ellipse((132, 20, 168, 62), fill=skin)
    draw.rectangle((143, 58, 157, 75), fill=skin)
    draw.polygon([(118, 75), (182, 75), (186, 190), (114, 190)], fill=skin)
    draw.polygon([(118, 78), (104, 180), (112, 182), (124, 90)], fill=skin)
    draw.polygon([(182, 78), (196, 180), (188, 182), (176, 90)], fill=skin)
    draw.polygon([(122, 190), (146, 190), (144, 380), (130, 380)], fill=skin)
    draw.polygon([(154, 190), (178, 190), (170, 380), (156, 380)], fill=skin)
    if kind == "vestido_largo":
        draw.polygon([(120, 95), (180, 95), (184, 150), (176, 372), (124, 372), (116, 150)],
                     fill=(150, 30, 45))
    elif kind == "blusa_pantalon":
        draw.polygon([(110, 76), (190, 76), (200, 150), (186, 152), (182, 195),
                      (118, 195), (114, 152), (100, 150)], fill=(235, 235, 230))
        draw.polygon([(118, 190), (182, 190), (176, 380), (154, 380), (150, 230),
                      (146, 380), (124, 380)], fill=(40, 60, 140))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class PhotoRecognitionTests(unittest.TestCase):
    def test_photo_of_long_dress_is_recognised_as_long_sleeveless_dress(self):
        sketch, contour = analyze_image_and_build_sketch(_photo_scene("vestido_largo"), "camisa")
        self.assertEqual(sketch["prenda"], "vestido")
        self.assertEqual(sketch["largo_categoria"], "largo")
        self.assertEqual(sketch["manga"], "sin_mangas")
        self.assertEqual(sketch.get("origen_analisis"), "foto")
        self.assertIsNotNone(contour)

    def test_photo_with_blouse_and_trousers_proposes_an_outfit(self):
        sketch, _ = analyze_image_and_build_sketch(_photo_scene("blusa_pantalon"), "camisa")
        self.assertEqual(sketch["prenda"], "conjunto")
        self.assertEqual(sketch["componentes"], ["camisa", "pantalon"])

    def test_long_dress_pattern_uses_floor_length_and_strapless_adds_straps(self):
        measurements = dict(STANDARD_SIZES["M"])
        short = compute_pattern_matrix("vestido", measurements, 1.0, "carta",
                                       {"silueta": "ajustada", "escote": "redondo",
                                        "manga": "sin_mangas", "largo_categoria": "cadera"})
        long_ = compute_pattern_matrix("vestido", measurements, 1.0, "carta",
                                       {"silueta": "ajustada", "escote": "corazon",
                                        "manga": "sin_mangas", "largo_categoria": "largo"})
        short_front = next(p for p in short["pieces"] if p["id"] == "vestido-del")
        long_front = next(p for p in long_["pieces"] if p["id"] == "vestido-del")
        self.assertGreater(long_front["height_cm"], short_front["height_cm"] + 35)
        self.assertIn("tirantes", [p["id"] for p in long_["pieces"]])
        # el ancho de busto del molde cubre un cuarto del contorno con holgura
        points = get_piece_polygon_points_cm(long_front, {"silueta": "ajustada"})
        quarter_chest = (measurements["pecho"] + measurements["holgura"]) / 4
        self.assertGreaterEqual(max(x for x, y in points if y < 10), quarter_chest)

    def test_confirmed_dress_length_is_used_as_is(self):
        matrix = compute_pattern_matrix(
            "vestido", dict(STANDARD_SIZES["M"]), 1.0, "a4",
            {"silueta": "recta", "escote": "redondo", "manga": "corta",
             "largo_categoria": "midi", "largo_vestido_cm": 120.0},
        )
        front = next(p for p in matrix["pieces"] if p["id"] == "vestido-del")
        self.assertEqual(front["height_cm"], 120.0)

    def test_sweetheart_dress_sketch_draws_straps_and_no_round_neck(self):
        svg = render_flat_sketch_svg({"prenda": "vestido", "silueta": "ajustada",
                                      "escote": "corazon", "manga": "sin_mangas",
                                      "largo_categoria": "largo", "tiene_abertura": True})
        self.assertIn("M 96,58 L 98,24", svg)
        self.assertNotIn("Q 110,48 128,32", svg)


def _suit_photo() -> bytes:
    """Foto sintética de un terno oscuro sobre pared lisa."""
    image = Image.new("RGB", (300, 400), (205, 185, 160))
    draw = ImageDraw.Draw(image)
    skin, suit = (214, 160, 130), (45, 48, 60)
    draw.ellipse((132, 20, 168, 62), fill=skin)
    draw.rectangle((143, 58, 157, 75), fill=skin)
    draw.polygon([(122, 190), (178, 190), (176, 380), (154, 380), (150, 230),
                  (146, 380), (124, 380)], fill=suit)
    draw.polygon([(110, 76), (190, 76), (204, 200), (194, 202), (186, 215),
                  (114, 215), (106, 202), (96, 200)], fill=suit)
    draw.polygon([(140, 76), (160, 76), (150, 120)], fill=(235, 235, 235))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class SuitAndAITests(unittest.TestCase):
    def test_suit_photo_on_plain_wall_is_recognised_as_terno(self):
        sketch, _ = analyze_image_and_build_sketch(_suit_photo(), "camisa")
        self.assertEqual(sketch["prenda"], "terno")
        self.assertEqual(sketch["componentes"], ["chaqueta", "pantalon"])
        self.assertEqual(sketch["manga"], "larga")

    def test_ai_costume_is_mapped_to_patternable_components(self):
        import json as _json
        from etapa_02_vision_bosquejo.analizador_ia import analyze_with_ai

        answer = {
            "prenda": "disfraz", "componentes": ["blusa", "pollera", "chaleco", "capa"],
            "silueta": "evasé", "escote": "corazón", "manga": "abullonada",
            "largo_categoria": "largo", "accesorios_sin_molde": ["capa", "corona"],
            "descripcion": "Disfraz de princesa.", "confianza": 80,
        }

        class Response:
            status_code = 200

            def json(self):
                return {"content": [{"type": "text", "text": _json.dumps(answer)}]}

        sent = {}

        def fake_post(url, headers, json, timeout):
            sent.update(url=url, headers=headers, body=json)
            return Response()

        result = analyze_with_ai(_suit_photo(), "sk-test", post=fake_post)
        self.assertEqual(result["prenda"], "conjunto")
        self.assertEqual(result["componentes"], ["camisa", "falda", "chaleco"])
        self.assertEqual(result["escote"], "corazon")
        self.assertIn("capa", result["resumen_ia"])
        self.assertEqual(sent["headers"]["x-api-key"], "sk-test")
        self.assertEqual(sent["body"]["messages"][0]["content"][0]["type"], "image")
        # el molde del disfraz se genera con todas sus piezas
        matrix = compute_pattern_matrix("conjunto", dict(STANDARD_SIZES["M"]), 1.0, "carta",
                                        {**DEFAULT_TECH_SKETCH, **result})
        self.assertEqual(matrix["components"], ["camisa", "falda", "chaleco"])

    def test_failed_ai_call_falls_back_to_local_analysis_with_a_warning(self):
        import etapa_02_vision_bosquejo.analizador_imagen as analyzer

        original = analyzer.analyze_with_ai

        def broken(image_bytes, api_key):
            raise RuntimeError("sin conexión")

        analyzer.analyze_with_ai = broken
        try:
            sketch, _ = analyzer.analyze_image_and_build_sketch(_suit_photo(), "camisa", api_key="x")
        finally:
            analyzer.analyze_with_ai = original
        self.assertEqual(sketch["prenda"], "terno")
        self.assertIn("sin conexión", sketch["aviso_ia"])


if __name__ == "__main__":
    unittest.main()
