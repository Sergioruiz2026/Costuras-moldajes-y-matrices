import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pyembroidery
from PIL import Image, ImageDraw

from etapa_06_bordado.editor_bordado import (
    add_text_object,
    apply_editor_changes,
    build_pes_from_design,
    design_from_image,
    design_warnings,
    editor_payload,
    new_design,
    object_bounds_mm,
)


def _logo_bytes() -> bytes:
    """Escudo simple: disco rojo con anillo azul alrededor."""
    image = Image.new("RGB", (400, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((20, 20, 380, 380), fill="#1D5FA8")
    draw.ellipse((32, 32, 368, 368), fill="#D52B32")  # anillo de ~2,4 mm
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class EditorDesignTests(unittest.TestCase):
    def setUp(self):
        self.design = design_from_image(_logo_bytes(), 130, 180, 80, 4, True)

    def test_image_becomes_fill_and_stroke_objects(self):
        objects = self.design["objects"]
        stitches = {o["name"]: o["stitch"] for o in objects}
        self.assertTrue(any(o["stitch"] == "tatami" for o in objects), stitches)
        self.assertTrue(any(o["stitch"] == "saten" for o in objects), stitches)
        # el diseño queda centrado en el bastidor
        x0 = min(object_bounds_mm(o)[0] for o in objects)
        x1 = max(object_bounds_mm(o)[2] for o in objects)
        self.assertAlmostEqual((x0 + x1) / 2, 65, delta=2)
        self.assertAlmostEqual(x1 - x0, 80 * 360 / 400, delta=2)  # la imagen tiene margen blanco
        json.dumps(editor_payload(self.design))  # serializable para el editor

    def test_editor_changes_stitch_color_order_and_delete(self):
        first, second = self.design["objects"][0], self.design["objects"][1]
        value = {
            "seq": 1,
            "objects": [{"id": first["id"], "stitch": "corrida", "color": "#000000"}],
            "order": [second["id"], first["id"]],
        }
        updated = apply_editor_changes(self.design, value)
        self.assertEqual([o["id"] for o in updated["objects"]], [second["id"], first["id"]])
        self.assertEqual(updated["objects"][1]["stitch"], "corrida")
        self.assertEqual(updated["objects"][1]["color"], "#000000")
        removed = apply_editor_changes(updated, {"seq": 2, "objects": [], "order": [first["id"]]})
        self.assertEqual(len(removed["objects"]), 1)
        # el diseño original no se modifica (deshacer)
        self.assertEqual(self.design["objects"][0]["stitch"], first["stitch"])

    def test_add_edit_and_duplicate_text(self):
        design = apply_editor_changes(self.design, {"seq": 1, "objects": [], "action": {
            "type": "add_text", "text": "Leo\nGaspar T.", "size": 8, "color": "#FFD100"}})
        text = design["objects"][-1]
        self.assertEqual(text["kind"], "texto")
        self.assertAlmostEqual(text["h"], 8 * 2 + 3, delta=6)  # dos líneas de ~8 mm
        wider = apply_editor_changes(design, {"seq": 2, "objects": [{"id": text["id"], "text": "Generación 2027"}]})
        self.assertGreater(wider["objects"][-1]["w"], text["w"])
        dup = apply_editor_changes(wider, {"seq": 3, "objects": [], "action": {"type": "duplicate", "id": text["id"]}})
        self.assertEqual(len(dup["objects"]), len(wider["objects"]) + 1)

    def test_pes_follows_sequence_colors_and_skips_hidden_objects(self):
        design = apply_editor_changes(self.design, {"seq": 1, "objects": [], "action": {
            "type": "add_text", "text": "LEO", "size": 10, "color": "#FFD100"}})
        design["objects"][-1]["y"] = 160
        result = build_pes_from_design(design, 6)
        self.assertEqual(result["colors"], [o["color"].upper() for o in design["objects"]])
        pattern = pyembroidery.read_pes(io.BytesIO(result["file_bytes"]))
        self.assertEqual(result["stitch_count"], pattern.count_stitch_commands(pyembroidery.STITCH))
        hidden = apply_editor_changes(design, {"seq": 2, "objects": [{"id": design["objects"][-1]["id"], "visible": False}]})
        result_hidden = build_pes_from_design(hidden, 6)
        self.assertNotIn("#FFD100", result_hidden["colors"])
        self.assertLess(result_hidden["stitch_count"], result["stitch_count"])

    def test_running_stitch_uses_far_fewer_stitches_than_fill(self):
        fill = next(o for o in self.design["objects"] if o["stitch"] == "tatami")
        only_fill = {**self.design, "objects": [fill]}
        run = apply_editor_changes(only_fill, {"seq": 1, "objects": [{"id": fill["id"], "stitch": "corrida"}]})
        self.assertLess(build_pes_from_design(run)["stitch_count"] * 5,
                        build_pes_from_design(only_fill)["stitch_count"])

    def test_objects_outside_safe_area_are_warned(self):
        design = new_design(100, 100)
        add_text_object(design, "Fuera", 10, x=96, y=50)
        self.assertTrue(design_warnings(design))
        design["objects"][0]["x"] = 50
        self.assertEqual(design_warnings(design), [])

    def test_editor_component_files_exist(self):
        from etapa_06_bordado import editor_ui
        html = os.path.join(os.path.dirname(editor_ui.__file__), "editor_component", "index.html")
        with open(html, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("streamlit:componentReady", content)
        self.assertIn("streamlit:setComponentValue", content)


if __name__ == "__main__":
    unittest.main()
