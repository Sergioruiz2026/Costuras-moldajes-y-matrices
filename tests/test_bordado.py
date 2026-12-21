import io
import unittest

import pyembroidery
import numpy as np
from PIL import Image, ImageDraw

from etapa_06_bordado.digitalizador_pes import (
    _sample_rows_for_fill,
    digitize_image_to_pes,
)


class PesDigitizerTests(unittest.TestCase):
    def _sample_image(self) -> bytes:
        image = Image.new("RGB", (80, 60), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((8, 8, 35, 50), fill="#D52B32")
        draw.ellipse((42, 12, 72, 48), fill="#1D5FA8")
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    def test_generates_pes_v6_with_complete_palette_colors(self):
        result = digitize_image_to_pes(
            self._sample_image(),
            hoop_width_mm=100,
            hoop_height_mm=100,
            design_width_mm=40,
            max_colors=4,
            row_spacing_mm=0.5,
        )

        self.assertTrue(result["file_bytes"].startswith(b"#PES"))
        self.assertGreater(result["stitch_count"], 0)
        self.assertGreaterEqual(len(result["colors"]), 2)
        self.assertLessEqual(len(result["colors"]), 4)
        self.assertEqual(result["width_mm"], 40)
        self.assertEqual(result["height_mm"], 30)
        self.assertEqual(result["pes_version"], 6)

        pattern = pyembroidery.read_pes(io.BytesIO(result["file_bytes"]))
        self.assertGreater(len(pattern.stitches), 0)
        self.assertGreaterEqual(len(pattern.threadlist), 2)
        self.assertEqual(
            result["stitch_count"],
            pattern.count_stitch_commands(pyembroidery.STITCH),
        )
        self.assertTrue(result["stitch_type"].startswith("Relleno por zonas"))
        self.assertEqual(result["row_spacing_mm"], 0.5)
        self.assertEqual(len(result["thread_steps"]), len(pattern.threadlist))
        self.assertEqual(
            len(result["thread_steps"]) - 1,
            pattern.count_stitch_commands(pyembroidery.COLOR_CHANGE),
        )
        self.assertEqual(
            sum(step["stitch_count"] for step in result["thread_steps"]),
            result["stitch_count"],
        )
        self.assertEqual(
            [step["color"] for step in result["thread_steps"]],
            result["colors"],
        )
        self.assertTrue(all(step["thread_length_mm"] > 0 for step in result["thread_steps"]))
        self.assertEqual(pattern.get_metadata("version"), 6)
        encoded_colors = {thread.hex_color().upper() for thread in pattern.threadlist}
        self.assertEqual(encoded_colors, set(result["colors"]))

    def test_adds_a_scan_row_for_a_thin_region_between_regular_rows(self):
        color_mask = np.zeros((8, 8), dtype=bool)
        color_mask[1, 3] = True

        self.assertIn(1, _sample_rows_for_fill(color_mask, 2))

    def test_background_does_not_consume_a_foreground_thread_color(self):
        result = digitize_image_to_pes(
            self._sample_image(),
            hoop_width_mm=100,
            hoop_height_mm=100,
            design_width_mm=40,
            max_colors=2,
            remove_light_background=True,
        )

        self.assertEqual(len(result["colors"]), 2)

    def test_keeps_enclosed_white_detail_when_removing_white_background(self):
        image = Image.new("RGB", (40, 40), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((4, 4, 35, 35), fill="#D52B32")
        draw.rectangle((16, 16, 23, 23), fill="white")
        output = io.BytesIO()
        image.save(output, format="PNG")

        result = digitize_image_to_pes(
            output.getvalue(),
            hoop_width_mm=100,
            hoop_height_mm=100,
            design_width_mm=40,
            max_colors=4,
            remove_light_background=True,
        )

        pattern = pyembroidery.read_pes(io.BytesIO(result["file_bytes"]))
        self.assertIn("#FFFFFF", {thread.hex_color().upper() for thread in pattern.threadlist})

    def test_trims_thread_before_jumping_across_the_hole_in_a_ring(self):
        image = Image.new("RGB", (64, 64), "white")
        draw = ImageDraw.Draw(image)
        draw.ellipse((4, 4, 60, 60), fill="#D52B32")
        draw.ellipse((22, 22, 42, 42), fill="white")
        output = io.BytesIO()
        image.save(output, format="PNG")

        result = digitize_image_to_pes(
            output.getvalue(),
            hoop_width_mm=100,
            hoop_height_mm=100,
            design_width_mm=64,
            max_colors=4,
            remove_light_background=True,
        )

        pattern = pyembroidery.read_pes(io.BytesIO(result["file_bytes"]))
        self.assertGreater(result["trim_count"], 0)
        self.assertGreater(
            pattern.count_stitch_commands(pyembroidery.TRIM),
            0,
        )
        self.assertEqual(
            sum(step["trim_count"] for step in result["thread_steps"]),
            result["trim_count"],
        )

    def test_rejects_design_that_exceeds_the_hoop(self):
        with self.assertRaisesRegex(ValueError, "no cabe"):
            digitize_image_to_pes(
                self._sample_image(),
                hoop_width_mm=100,
                hoop_height_mm=25,
                design_width_mm=40,
            )

    def test_requires_a_visible_motif_when_removing_light_background(self):
        image = Image.new("RGB", (32, 32), "white")
        output = io.BytesIO()
        image.save(output, format="PNG")

        with self.assertRaisesRegex(ValueError, "No se encontró un motivo visible"):
            digitize_image_to_pes(
                output.getvalue(),
                hoop_width_mm=100,
                hoop_height_mm=100,
                design_width_mm=40,
            )


if __name__ == "__main__":
    unittest.main()
