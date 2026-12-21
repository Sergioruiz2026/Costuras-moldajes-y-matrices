"""
Etapa 02B: Generador SVG del Bosquejo Técnico Vectorizado (Flat Sketch).
"""
from typing import Dict, Any, List
from etapa_01_nucleo.constantes import build_component_sketch


def render_flat_sketch_svg(sketch: Dict[str, Any]) -> str:
    """Dibuja el figurín técnico vectorial limpio a partir de los parámetros detectados."""
    prenda = sketch.get("prenda", "camisa")
    silueta = sketch.get("silueta", "recta")
    escote = sketch.get("escote", "camisero")
    manga = sketch.get("manga", "larga")
    largo_cat = sketch.get("largo_categoria", "cadera")
    if prenda in ("terno", "conjunto"):
        allowed = {
            "polera", "camisa", "blusa_envolvente", "vestido", "falda",
            "pantalon", "pantalon_palazzo", "short", "chaleco", "delantal",
            "bolso", "chaqueta",
        }
        defaults = (
            ["chaqueta", "pantalon"]
            if prenda == "terno"
            else ["blusa_envolvente", "pantalon_palazzo"]
        )
        components = [part for part in sketch.get("componentes", defaults) if part in allowed]
        if not components:
            components = defaults
        parts = [
            f'<svg viewBox="0 0 {220 * len(components)} 225" width="100%" height="235" '
            f'role="img" aria-label="Bosquejo del conjunto: {", ".join(components)}" '
            f'data-prenda="{prenda}" xmlns="http://www.w3.org/2000/svg" '
            'style="background:#FCF9F4;border-radius:12px;border:1px solid #DDD2C2;">',
            f'<title>Bosquejo técnico del {prenda}</title>',
        ]
        for index, component in enumerate(components):
            component_sketch = build_component_sketch(sketch, component)
            child_svg = render_flat_sketch_svg(component_sketch)
            child_content = child_svg.split(">", 1)[1].rsplit("</svg>", 1)[0]
            parts.append(f'<g transform="translate({index * 220},0)">{child_content}</g>')
        parts.append("</svg>")
        return "\n".join(parts)

    hem_half_w = 66 if silueta == "evase" else (58 if silueta == "oversize" else (40 if silueta == "ajustada" else 48))
    waist_half_w = 34 if silueta == "ajustada" else (54 if silueta == "oversize" else 42)
    chest_half_w = 54 if silueta == "oversize" else 45
    hem_y = 112 if largo_cat == "crop" else (135 if largo_cat == "cintura" else (182 if largo_cat == "midi" else (196 if largo_cat == "largo" else 156)))

    parts: List[str] = [
        f'<svg viewBox="0 0 220 225" width="100%" height="235" role="img" aria-label="Bosquejo técnico de {prenda}" data-prenda="{prenda}" xmlns="http://www.w3.org/2000/svg" style="background:#FCF9F4;border-radius:12px;border:1px solid #DDD2C2;">',
        '<line x1="110" y1="12" x2="110" y2="210" stroke="#E2D9CE" stroke-dasharray="3,3" stroke-width="1"/>',
    ]

    if prenda == "bolso":
        parts.extend([
            '<path d="M 82,66 L 82,43 Q 82,22 110,22 Q 138,22 138,43 L 138,66" fill="none" stroke="#1E1B18" stroke-width="4"/>',
            '<path d="M 63,65 L 157,65 L 151,178 Q 110,196 69,178 Z" fill="#FFFFFF" stroke="#1E1B18" stroke-width="2"/>',
            '<line x1="66" y1="78" x2="154" y2="78" stroke="#8C3B2B" stroke-width="2"/>',
        ])
        if sketch.get("tiene_bolsillos"):
            parts.append('<path d="M 83,112 L 137,112 L 134,150 L 86,150 Z" fill="#FCF9F4" stroke="#5C5146" stroke-width="1.5"/>')
        if sketch.get("tiene_cierre"):
            parts.append('<line x1="66" y1="70" x2="154" y2="70" stroke="#1E1B18" stroke-width="1.5"/>')
    elif prenda == "delantal":
        parts.extend([
            '<path d="M 90,47 Q 110,60 130,47 L 133,103 L 160,192 Q 110,205 60,192 L 87,103 Z" fill="#FFFFFF" stroke="#1E1B18" stroke-width="2"/>',
            '<path d="M 90,49 Q 110,13 130,49" fill="none" stroke="#8C3B2B" stroke-width="3"/>',
            '<path d="M 86,101 Q 65,104 52,118 M 134,101 Q 155,104 168,118" fill="none" stroke="#8C3B2B" stroke-width="3"/>',
        ])
        if sketch.get("tiene_bolsillos"):
            parts.append('<path d="M 88,129 L 132,129 L 130,159 L 90,159 Z" fill="#FCF9F4" stroke="#5C5146" stroke-width="1.5"/>')
    elif prenda == "short":
        parts.append('<rect x="74" y="38" width="72" height="13" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.6"/>')
        parts.append(
            '<path d="M 74,51 L 70,112 L 101,115 L 110,78 L 119,115 L 150,112 L 146,51 Z" '
            'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
        )
        parts.append('<path d="M 110,51 L 110,78" fill="none" stroke="#1E1B18" stroke-width="1.3"/>')
        if sketch.get("tiene_cierre"):
            parts.append('<path d="M 110,55 L 110,79 M 105,57 L 115,57" fill="none" stroke="#8C3B2B" stroke-width="1.4"/>')
        if sketch.get("tiene_bolsillos"):
            parts.append('<path d="M 78,58 L 96,63 L 92,82 L 78,78 Z M 142,58 L 124,63 L 128,82 L 142,78 Z" fill="none" stroke="#5C5146" stroke-width="1.2"/>')
    elif prenda == "pantalon_palazzo":
        parts.append('<rect x="74" y="34" width="72" height="13" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.6"/>')
        parts.append(
            '<path d="M 74,47 L 146,47 L 158,198 L 119,198 L 110,94 L 101,198 L 62,198 Z" '
            'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
        )
        parts.append('<line x1="110" y1="47" x2="110" y2="94" stroke="#1E1B18" stroke-width="1.3"/>')
        if sketch.get("tiene_bolsillos"):
            parts.append('<path d="M 78,53 L 94,58 L 91,77 M 142,53 L 126,58 L 129,77" fill="none" stroke="#5C5146" stroke-width="1.2"/>')
    elif prenda == "blusa_envolvente":
        parts.extend([
            '<path d="M 92,31 L 78,39 L 65,67 L 76,84 L 70,139 L 55,171 Q 110,190 165,158 L 151,84 L 163,67 L 142,39 L 128,31 Z" fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>',
            '<path d="M 92,31 L 110,62 L 142,39 L 151,84 L 125,119 L 165,158 L 124,174 L 92,108 Z" fill="#F1E8DF" stroke="#8C3B2B" stroke-width="1.5"/>',
            '<path d="M 128,31 L 110,62 L 78,39 L 76,84 L 98,119 L 55,171 L 94,181 L 124,119 Z" fill="none" stroke="#5C5146" stroke-width="1.4"/>',
            '<path d="M 78,39 Q 110,76 142,39" fill="none" stroke="#1E1B18" stroke-width="1.5"/>',
        ])
    elif prenda == "pantalon":
        parts.append('<rect x="74" y="32" width="72" height="12" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.6"/>')
        parts.append(
            f'<path d="M 74,44 L {110 - hem_half_w},198 L 102,198 L 110,94 L 118,198 L {110 + hem_half_w},198 L 146,44 Z" '
            'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
        )
        parts.append('<line x1="110" y1="44" x2="110" y2="90" stroke="#1E1B18" stroke-width="1.4"/>')
        if sketch.get("tiene_pinzas"):
            parts.append('<line x1="90" y1="44" x2="92" y2="68" stroke="#8C3B2B" stroke-width="1.3"/>')
            parts.append('<line x1="130" y1="44" x2="128" y2="68" stroke="#8C3B2B" stroke-width="1.3"/>')
    elif prenda == "falda":
        parts.append('<rect x="76" y="42" width="68" height="11" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.6"/>')
        parts.append(
            f'<path d="M 76,53 L {110 - hem_half_w},{hem_y} L {110 + hem_half_w},{hem_y} L 144,53 Z" '
            'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
        )
        if sketch.get("tiene_pliegues"):
            parts.append(f'<line x1="94" y1="53" x2="{110 - hem_half_w * 0.45}" y2="{hem_y}" stroke="#5C5146" stroke-width="1.2"/>')
            parts.append(f'<line x1="126" y1="53" x2="{110 + hem_half_w * 0.45}" y2="{hem_y}" stroke="#5C5146" stroke-width="1.2"/>')
    else:
        if manga != "sin_mangas":
            sleeve_end_y = 74 if manga == "corta" else (114 if manga == "tres_cuartos" else 148)
            puff = 14 if manga == "abullonada" else 0
            parts.append(
                f'<path d="M {110 - chest_half_w + 4},38 Q {110 - chest_half_w - 24 - puff},{(38 + sleeve_end_y)/2} '
                f'{110 - chest_half_w - 24},{sleeve_end_y} L {110 - chest_half_w - 10},{sleeve_end_y + 3} L {110 - chest_half_w},72" '
                'fill="#FCF9F4" stroke="#1E1B18" stroke-width="1.7"/>'
            )
            parts.append(
                f'<path d="M {110 + chest_half_w - 4},38 Q {110 + chest_half_w + 24 + puff},{(38 + sleeve_end_y)/2} '
                f'{110 + chest_half_w + 24},{sleeve_end_y} L {110 + chest_half_w + 10},{sleeve_end_y + 3} L {110 + chest_half_w},72" '
                'fill="#FCF9F4" stroke="#1E1B18" stroke-width="1.7"/>'
            )

        if prenda == "vestido" and escote == "corazon":
            # Vestido strapless / escote corazón con tirantes finos
            dress_hem_half_w = {"ajustada": 40, "recta": 48, "oversize": 58}.get(
                silueta, max(hem_half_w, 60 if largo_cat in ("midi", "largo") else 54)
            )
            hip_half_w = min(dress_hem_half_w, waist_half_w + 8)
            parts.append(
                '<path d="M 96,58 L 98,24 M 124,58 L 122,24" fill="none" '
                'stroke="#1E1B18" stroke-width="1.6"/>'
            )
            parts.append(
                f'<path d="M {110 - chest_half_w + 6},62 Q 92,44 110,60 Q 128,44 {110 + chest_half_w - 6},62 '
                f'L {110 + waist_half_w},104 L {110 + hip_half_w},132 '
                f'L {110 + dress_hem_half_w},{hem_y} L {110 - dress_hem_half_w},{hem_y} '
                f'L {110 - hip_half_w},132 L {110 - waist_half_w},104 Z" '
                'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
            )
            parts.append(
                f'<line x1="{110 - waist_half_w}" y1="104" x2="{110 + waist_half_w}" '
                'y2="104" stroke="#8C3B2B" stroke-width="1.4"/>'
            )
            if sketch.get("tiene_abertura"):
                slit_x = 110 + dress_hem_half_w * 0.45
                parts.append(
                    f'<path d="M {slit_x:.0f},{hem_y} L {slit_x - 2:.0f},{hem_y - (hem_y - 132) * 0.55:.0f}" '
                    'fill="none" stroke="#8C3B2B" stroke-width="1.5"/>'
                )
        elif prenda == "vestido":
            dress_hem_half_w = {"ajustada": 44, "recta": 50}.get(silueta, max(
                hem_half_w, 60 if largo_cat in ("midi", "largo") else 54
            )) if largo_cat in ("midi", "largo") else max(hem_half_w, 54)
            parts.append(
                f'<path d="M 92,32 L {110 - chest_half_w + 4},38 L {110 - chest_half_w},72 '
                f'L {110 - waist_half_w},104 L {110 - dress_hem_half_w},{hem_y} '
                f'L {110 + dress_hem_half_w},{hem_y} L {110 + waist_half_w},104 '
                f'L {110 + chest_half_w},72 L {110 + chest_half_w - 4},38 L 128,32 Z" '
                'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
            )
            parts.append(
                f'<line x1="{110 - waist_half_w}" y1="104" x2="{110 + waist_half_w}" '
                'y2="104" stroke="#8C3B2B" stroke-width="1.4"/>'
            )
        else:
            parts.append(
                f'<path d="M 92,32 L {110 - chest_half_w + 4},38 L {110 - chest_half_w},72 L {110 - waist_half_w},104 '
                f'L {110 - hem_half_w},{hem_y} L {110 + hem_half_w},{hem_y} L {110 + waist_half_w},104 '
                f'L {110 + chest_half_w},72 L {110 + chest_half_w - 4},38 L 128,32 Z" '
                'fill="#FFFFFF" stroke="#1E1B18" stroke-width="1.8"/>'
            )

        if prenda == "vestido" and escote != "corazon" and sketch.get("tiene_abertura"):
            parts.append(
                f'<path d="M 128,{hem_y} L 126,{hem_y - 40}" fill="none" stroke="#8C3B2B" stroke-width="1.5"/>'
            )

        if prenda == "chaleco":
            parts.append('<path d="M 92,37 L 110,73 L 128,37 M 110,73 L 110,166" fill="none" stroke="#8C3B2B" stroke-width="1.5"/>')
            parts.append('<path d="M 70,55 Q 82,61 84,82 M 150,55 Q 138,61 136,82" fill="none" stroke="#5C5146" stroke-width="1.3"/>')
        elif prenda == "chaqueta":
            parts.append('<path d="M 92,32 L 83,52 L 103,67 L 110,43 L 117,67 L 137,52 L 128,32" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.5"/>')
            parts.append('<line x1="110" y1="57" x2="110" y2="177" stroke="#5C5146" stroke-width="1.2"/>')

        if escote == "corazon" and prenda == "vestido":
            pass  # el escote ya forma parte del contorno
        elif escote == "corazon":
            parts.append('<path d="M 92,34 Q 100,52 110,58 Q 120,52 128,34" fill="none" stroke="#1E1B18" stroke-width="1.8"/>')
        elif escote == "v":
            parts.append('<path d="M 92,32 L 110,68 L 128,32" fill="none" stroke="#1E1B18" stroke-width="1.8"/>')
        elif escote == "camisero" or prenda == "chaqueta":
            parts.append('<path d="M 92,32 L 110,56 L 128,32" fill="#FCF9F4" stroke="#1E1B18" stroke-width="1.6"/>')
            parts.append('<polygon points="92,32 82,46 102,48 110,38" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.4"/>')
            parts.append('<polygon points="128,32 138,46 118,48 110,38" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.4"/>')
        elif escote == "alto":
            parts.append('<rect x="93" y="22" width="34" height="11" rx="2" fill="#EFE7DB" stroke="#1E1B18" stroke-width="1.5"/>')
        else:
            parts.append('<path d="M 92,32 Q 110,48 128,32" fill="none" stroke="#1E1B18" stroke-width="1.8"/>')

        if sketch.get("tiene_botones"):
            parts.append(f'<line x1="110" y1="56" x2="110" y2="{hem_y}" stroke="#1E1B18" stroke-width="1"/>')
            for by in [68, 86, 104, 122, 140]:
                if by < hem_y - 6:
                    parts.append(f'<circle cx="110" cy="{by}" r="2.2" fill="#8C3B2B"/>')
        if sketch.get("tiene_bolsillos") and prenda == "camisa":
            parts.append('<path d="M 121,78 L 143,78 L 143,101 L 132,106 L 121,101 Z" fill="#FCF9F4" stroke="#1E1B18" stroke-width="1.3"/>')
        elif sketch.get("tiene_bolsillos") and prenda == "chaqueta":
            parts.append('<path d="M 76,100 L 98,100 L 98,122 L 87,127 L 76,122 Z" fill="#FCF9F4" stroke="#1E1B18" stroke-width="1.3"/>')
            parts.append('<path d="M 122,100 L 144,100 L 144,122 L 133,127 L 122,122 Z" fill="#FCF9F4" stroke="#1E1B18" stroke-width="1.3"/>')
        elif sketch.get("tiene_bolsillos") and prenda == "chaleco":
            parts.append('<path d="M 84,100 L 101,104 L 99,126 L 85,122 Z M 136,100 L 119,104 L 121,126 L 135,122 Z" fill="none" stroke="#5C5146" stroke-width="1.2"/>')

    garment_label = {
        "camisa": "CAMISA",
        "polera": "POLERA",
        "blusa_envolvente": "TOP CRUZADO",
        "vestido": "VESTIDO",
        "falda": "FALDA",
        "pantalon": "PANTALÓN",
        "pantalon_palazzo": "PANTALÓN PALAZZO",
        "short": "SHORT",
        "chaleco": "CHALECO",
        "delantal": "DELANTAL",
        "bolso": "BOLSO",
        "chaqueta": "CHAQUETA",
    }.get(prenda, prenda.upper())
    parts.append(
        f'<text x="12" y="216" font-size="9" font-family="sans-serif" fill="#8C3B2B" font-weight="bold">'
        f'FLAT SKETCH · {garment_label} · {silueta.upper()}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)
