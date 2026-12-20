"""
Etapa 03B: Renderizado SVG en pantalla y generación de PDF multipágina a escala 1:1
en tamaño Carta, Oficio o A4 con guías de ensamblaje (A1, A2, B1...).
"""
import io
from typing import Dict, Any, List, Optional
from xml.sax.saxutils import escape
from etapa_03_motor_matriz.patronaje_2d import get_piece_polygon_points_cm

try:
    from reportlab.pdfgen import canvas as pdf_canvas
    from reportlab.lib.units import cm as RL_CM
    from reportlab.pdfbase.pdfmetrics import stringWidth
    HAS_REPORTLAB = True
except ImportError:
    HAS_REPORTLAB = False


def _wrap_svg_text(text: str, max_chars: int) -> List[str]:
    words = str(text).split()
    lines: List[str] = []
    current = ""
    for word in words:
        if current and len(current) + len(word) + 1 > max_chars:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines or [""]


def _wrap_pdf_text(text: str, font: str, font_size: float, max_width: float) -> List[str]:
    lines: List[str] = []
    current = ""
    for word in str(text).split():
        candidate = f"{current} {word}".strip()
        if current and stringWidth(candidate, font, font_size) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


def render_matrix_svg(
    matrix_data: Dict[str, Any],
    seam_allowance: float,
    tech_sketch: Dict[str, Any],
    show_grid: bool = True,
) -> str:
    """Genera el SVG interactivo del pliego maestro con cuadrícula de páginas."""
    scale = 5.4
    paper = matrix_data["paper"]
    cols, rows = matrix_data["cols"], matrix_data["rows"]
    step_w = paper["printable_w"] - matrix_data.get("overlap_cm", 1.0)
    step_h = paper["printable_h"] - matrix_data.get("overlap_cm", 1.0)
    svg_w = (cols - 1) * step_w * scale + paper["printable_w"] * scale
    svg_h = (rows - 1) * step_h * scale + paper["printable_h"] * scale

    out: List[str] = [
        f'<svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" xmlns="http://www.w3.org/2000/svg" '
        'style="background:#FAF7F2;border:1px solid #D8CEC0;border-radius:8px;display:block;">',
        f'<defs><pattern id="cmGrid" width="{5*scale}" height="{5*scale}" patternUnits="userSpaceOnUse">'
        f'<path d="M {5*scale} 0 L 0 0 0 {5*scale}" fill="none" stroke="#EDE6DC" stroke-width="0.8"/></pattern></defs>',
        '<rect width="100%" height="100%" fill="url(#cmGrid)"/>',
    ]

    if show_grid:
        page_w = paper["printable_w"] * scale
        page_h = paper["printable_h"] * scale
        for r_idx in range(rows):
            for c_idx in range(cols):
                x, y = c_idx * step_w * scale, r_idx * step_h * scale
                label = f"{chr(65 + r_idx)}{c_idx + 1}"
                out.append(f'<rect x="{x}" y="{y}" width="{page_w}" height="{page_h}" fill="none" stroke="#8FA4A8" stroke-width="1.2" stroke-dasharray="6,4"/>')
                out.append(f'<text x="{x + page_w - 30}" y="{y + 18}" font-size="11" font-family="monospace" font-weight="bold" fill="#5D7478">{label}</text>')

    for piece in matrix_data["pieces"]:
        px, py = piece["x_cm"] * scale, piece["y_cm"] * scale
        seam_px = seam_allowance * scale
        inner_w, inner_h = piece["width_cm"] * scale, piece["height_cm"] * scale
        outer_w, outer_h = piece["total_width_cm"] * scale, piece["total_height_cm"] * scale

        out.append(f'<g transform="translate({px}, {py})">')
        if seam_allowance > 0:
            out.append(f'<rect x="0" y="0" width="{outer_w}" height="{outer_h}" rx="6" fill="rgba(140, 59, 43, 0.05)" stroke="#8C3B2B" stroke-width="1.3" stroke-dasharray="5,3"/>')

        pts = get_piece_polygon_points_cm(piece, tech_sketch)
        pts_str = " ".join(f"{x * scale:.1f},{y * scale:.1f}" for x, y in pts)

        out.append(f'<g transform="translate({seam_px}, {seam_px})">')
        out.append(f'<polygon points="{pts_str}" fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>')
        label_x = inner_w * 0.5
        max_label_width = inner_w * 0.65
        name_font = max(6.0, min(8.5, inner_w * 0.04))
        name_lines = _wrap_svg_text(
            piece["nombre"], max(8, int(max_label_width / (name_font * 0.72)))
        )
        qty_font = 6.5
        qty_lines = _wrap_svg_text(
            piece["cut_qty"], max(8, int(max_label_width / (qty_font * 0.72)))
        )
        line_height = 13
        details_height = 15 + len(qty_lines) * 12
        total_label_height = len(name_lines) * line_height + details_height
        label_top = max(
            name_font,
            inner_h * 0.27 - total_label_height * 0.5,
        )
        label_lines = [
            (line, name_font, "#1E1B18", "bold")
            for line in name_lines
        ]
        label_lines.append(
            (f'{piece["width_cm"]} × {piece["height_cm"]} cm', 6.5, "#5C5146", "normal")
        )
        label_lines.extend((line, qty_font, "#8C3B2B", "bold") for line in qty_lines)
        text_y = label_top
        out.append(f'<g data-piece-label="{escape(str(piece["id"]))}">')
        for line_index, (line, font_size, fill, weight) in enumerate(label_lines):
            if line_index == len(name_lines):
                text_y += 2
            escaped_line = escape(line)
            estimated_width = len(line) * font_size * 0.62
            fit_attrs = (
                f' textLength="{max_label_width:.1f}" lengthAdjust="spacingAndGlyphs"'
                if estimated_width > max_label_width
                else ""
            )
            out.append(
                f'<text x="{label_x:.1f}" y="{text_y:.1f}" text-anchor="middle" '
                f'font-size="{font_size:.1f}" font-family="sans-serif" font-weight="{weight}" '
                f'fill="{fill}"{fit_attrs}>{escaped_line}</text>'
            )
            text_y += 13
        out.append("</g>")
        out.append("</g></g>")

    out.append("</svg>")
    return "\n".join(out)


def generate_printable_pdf_bytes(
    design_title: str,
    selected_size: str,
    seam_allowance: float,
    matrix_data: Dict[str, Any],
    tech_sketch: Dict[str, Any],
) -> Optional[bytes]:
    """Genera índice, mosaico 1:1 y guía de armado en Carta, Oficio o A4."""
    if not HAS_REPORTLAB:
        return None

    buf = io.BytesIO()
    paper = matrix_data["paper"]
    page_w_pt, page_h_pt = paper["width_cm"] * RL_CM, paper["height_cm"] * RL_CM
    printable_w_cm, printable_h_cm = paper["printable_w"], paper["printable_h"]
    margin_x_cm = (paper["width_cm"] - printable_w_cm) / 2.0
    margin_y_cm = (paper["height_cm"] - printable_h_cm) / 2.0

    rows, cols = matrix_data["rows"], matrix_data["cols"]
    overlap_cm = matrix_data.get("overlap_cm", 1.0)
    step_w = printable_w_cm - overlap_cm
    step_h = printable_h_cm - overlap_cm
    c = pdf_canvas.Canvas(buf, pagesize=(page_w_pt, page_h_pt))

    c.setFont("Helvetica-Bold", 18)
    c.drawString(2 * RL_CM, (paper["height_cm"] - 2.2) * RL_CM, "Índice de ensamblaje")
    c.setFont("Helvetica", 10)
    c.drawString(2 * RL_CM, (paper["height_cm"] - 3.2) * RL_CM, f"{design_title} · Talla {selected_size} · {rows * cols} hojas")
    c.drawString(2 * RL_CM, (paper["height_cm"] - 4.0) * RL_CM, f"Formato {paper['id'].upper()} · solape para pegado: {overlap_cm:g} cm")
    map_x, map_y = 2 * RL_CM, (paper["height_cm"] - 6.0) * RL_CM
    cell_w, cell_h = 2.4 * RL_CM, 2.4 * RL_CM
    for r_idx in range(rows):
        for c_idx in range(cols):
            x = map_x + c_idx * cell_w
            y = map_y - (r_idx + 1) * cell_h
            c.rect(x, y, cell_w, cell_h)
            c.setFont("Helvetica-Bold", 8)
            c.drawCentredString(x + cell_w / 2, y + cell_h / 2, f"{chr(65 + r_idx)}{c_idx + 1}")
    c.setFont("Helvetica", 9)
    c.drawString(2 * RL_CM, 2 * RL_CM, "Une las hojas siguiendo las coordenadas. Recorta por el borde de la zona imprimible y alinea las marcas.")
    c.showPage()

    for r_idx in range(rows):
        for c_idx in range(cols):
            sheet_label = f"{chr(65 + r_idx)}{c_idx + 1}"
            origin_x_cm = c_idx * step_w
            origin_y_cm = r_idx * step_h

            c.setStrokeColorRGB(0.55, 0.64, 0.66)
            c.setDash(4, 3)
            c.rect(margin_x_cm * RL_CM, margin_y_cm * RL_CM, printable_w_cm * RL_CM, printable_h_cm * RL_CM)
            c.setDash()

            c.setFont("Helvetica-Bold", 9)
            c.setFillColorRGB(0.12, 0.11, 0.09)
            c.drawString(
                (margin_x_cm + 0.4) * RL_CM,
                (paper["height_cm"] - margin_y_cm + 0.25) * RL_CM,
                f"COSTURAS LORETO · {design_title.upper()} | Talla {selected_size} | Hoja {sheet_label} de {rows*cols} ({paper['id'].upper()})",
            )
            c.setFont("Helvetica", 7)
            c.drawRightString((paper["width_cm"] - margin_x_cm - 0.4) * RL_CM, (paper["height_cm"] - margin_y_cm + 0.25) * RL_CM, "Imprimir al 100 % / tamaño real, no ajustar a página")

            if r_idx == 0 and c_idx == 0:
                cal_x, cal_y = (margin_x_cm + 0.5) * RL_CM, (margin_y_cm + 0.5) * RL_CM
                c.setStrokeColorRGB(0.55, 0.23, 0.17)
                c.rect(cal_x, cal_y, 5.0 * RL_CM, 5.0 * RL_CM)
                c.setFont("Helvetica", 7)
                c.drawString(cal_x, cal_y + 5.15 * RL_CM, "Cuadrado de calibración 5 × 5 cm")

            rule_x, rule_y = (margin_x_cm + 6.0) * RL_CM, (margin_y_cm + 0.45) * RL_CM
            c.setStrokeColorRGB(0.1, 0.1, 0.1)
            c.setLineWidth(0.8)
            c.line(rule_x, rule_y, rule_x + 10 * RL_CM, rule_y)
            c.line(rule_x, rule_y - 2, rule_x, rule_y + 2)
            c.line(rule_x + 10 * RL_CM, rule_y - 2, rule_x + 10 * RL_CM, rule_y + 2)
            c.setFont("Helvetica", 6)
            c.drawCentredString(rule_x + 5 * RL_CM, rule_y + 3, "Regla de verificación: 10 cm")

            # Registration crosses at the printable tile corners help align the overlap.
            c.setStrokeColorRGB(0.55, 0.23, 0.17)
            for mark_x, mark_y in (
                (margin_x_cm, margin_y_cm),
                (margin_x_cm + printable_w_cm, margin_y_cm),
                (margin_x_cm, margin_y_cm + printable_h_cm),
                (margin_x_cm + printable_w_cm, margin_y_cm + printable_h_cm),
            ):
                c.line((mark_x - 0.15) * RL_CM, mark_y * RL_CM, (mark_x + 0.15) * RL_CM, mark_y * RL_CM)
                c.line(mark_x * RL_CM, (mark_y - 0.15) * RL_CM, mark_x * RL_CM, (mark_y + 0.15) * RL_CM)

            c.saveState()
            clip = c.beginPath()
            clip.rect(margin_x_cm * RL_CM, margin_y_cm * RL_CM, printable_w_cm * RL_CM, printable_h_cm * RL_CM)
            c.clipPath(clip, stroke=0)

            for piece in matrix_data["pieces"]:
                local_x_cm = margin_x_cm + (piece["x_cm"] - origin_x_cm)
                local_top_y_cm = paper["height_cm"] - margin_y_cm - (piece["y_cm"] - origin_y_cm)

                if seam_allowance > 0:
                    c.setStrokeColorRGB(0.55, 0.23, 0.17)
                    c.setDash(4, 2)
                    c.rect(
                        local_x_cm * RL_CM,
                        (local_top_y_cm - piece["total_height_cm"]) * RL_CM,
                        piece["total_width_cm"] * RL_CM,
                        piece["total_height_cm"] * RL_CM,
                    )
                    c.setDash()

                pts = get_piece_polygon_points_cm(piece, tech_sketch)
                p_obj = c.beginPath()
                for idx, (vx, vy) in enumerate(pts):
                    px_pt = (local_x_cm + seam_allowance + vx) * RL_CM
                    py_pt = (local_top_y_cm - seam_allowance - vy) * RL_CM
                    if idx == 0:
                        p_obj.moveTo(px_pt, py_pt)
                    else:
                        p_obj.lineTo(px_pt, py_pt)
                p_obj.close()
                c.setStrokeColorRGB(0.1, 0.1, 0.1)
                c.setLineWidth(1.3)
                c.drawPath(p_obj, stroke=1, fill=0)

                center_x = piece["x_cm"] + seam_allowance + piece["width_cm"] / 2
                center_y = piece["y_cm"] + seam_allowance + piece["height_cm"] / 2
                if (origin_x_cm <= center_x <= origin_x_cm + printable_w_cm
                        and origin_y_cm <= center_y <= origin_y_cm + printable_h_cm):
                    label_x = local_x_cm + piece["total_width_cm"] / 2
                    label_y = local_top_y_cm - piece["total_height_cm"] / 2
                    max_label_width = max(1.0, (piece["width_cm"] - 0.6) * RL_CM)
                    name_font_size = 6.5
                    name_lines = _wrap_pdf_text(
                        piece["nombre"],
                        "Helvetica-Bold",
                        name_font_size,
                        max_label_width,
                    )
                    details_font_size = 5.5
                    detail_lines = _wrap_pdf_text(
                        f"{selected_size} · {piece['cut_qty']}",
                        "Helvetica",
                        details_font_size,
                        max_label_width,
                    )
                    label_height = (
                        len(name_lines) * (name_font_size + 3)
                        + len(detail_lines) * (details_font_size + 3)
                    )
                    text_y = label_y * RL_CM + label_height * 0.5
                    c.setFillColorRGB(0.08, 0.07, 0.07)
                    c.setFont("Helvetica-Bold", name_font_size)
                    for line in name_lines:
                        c.drawCentredString(label_x * RL_CM, text_y, line)
                        text_y -= name_font_size + 3
                    c.setFont("Helvetica", details_font_size)
                    for line in detail_lines:
                        c.drawCentredString(label_x * RL_CM, text_y, line)
                        text_y -= details_font_size + 3
                    grain_x = (local_x_cm + piece["total_width_cm"] / 2) * RL_CM
                    grain_y = (local_top_y_cm - piece["total_height_cm"] * 0.72) * RL_CM
                    grain_len = min(piece["height_cm"] * 0.42, 14.0) * RL_CM
                    c.setStrokeColorRGB(0.12, 0.25, 0.31)
                    c.line(grain_x, grain_y - grain_len / 2, grain_x, grain_y + grain_len / 2)
                    c.line(grain_x, grain_y + grain_len / 2, grain_x - 2, grain_y + grain_len / 2 - 4)
                    c.line(grain_x, grain_y + grain_len / 2, grain_x + 2, grain_y + grain_len / 2 - 4)
                    c.setFont("Helvetica", 5)
                    c.drawCentredString(grain_x, grain_y + grain_len / 2 + 3, "HILO")

                c.setStrokeColorRGB(0.12, 0.25, 0.31)
                notch_x = (local_x_cm + seam_allowance + piece["width_cm"] * 0.5) * RL_CM
                notch_y = (local_top_y_cm - seam_allowance) * RL_CM
                c.line(notch_x - 2, notch_y, notch_x, notch_y - 4)
                c.line(notch_x, notch_y - 4, notch_x + 2, notch_y)

            c.restoreState()
            c.showPage()

    c.setFont("Helvetica-Bold", 16)
    c.drawString(2 * RL_CM, (paper["height_cm"] - 2.5) * RL_CM, "Instrucciones de armado")
    c.setFont("Helvetica", 10)
    instructions = [
        "1. Imprime todas las hojas al 100 % / tamaño real; desactiva «ajustar a página».",
        "2. Mide el cuadrado de calibración de la primera hoja: debe medir 5 × 5 cm.",
        "3. Comprueba también la regla de 10 cm impresa en cada página.",
        "4. Ordena el mosaico por coordenadas (A1, A2, B1…) usando el índice.",
        f"5. Recorta un borde de cada solape de {overlap_cm:g} cm, alinea las cruces y pega las hojas.",
        "6. Recorta las piezas por la línea continua; la línea discontinua indica el margen de costura.",
        "7. Respeta la línea de hilo, los piquetes y las indicaciones de corte de cada pieza.",
        "Haz una prueba en tela económica (tela de ensayo) antes de cortar la tela definitiva.",
    ]
    for idx, instruction in enumerate(instructions):
        c.drawString(2 * RL_CM, (paper["height_cm"] - 4.0 - idx * 0.8) * RL_CM, instruction)
    c.save()
    return buf.getvalue()
