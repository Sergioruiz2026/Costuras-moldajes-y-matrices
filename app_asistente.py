"""Asistente web Costuras Loreto — Moldería 1:1 y Bordado a Máquina.

Rediseño profesional: tabs, stepper, CSS con variables, responsive.
Toda la lógica de negocio permanece intacta; solo cambia presentación.
"""
import base64
import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List

import streamlit as st
import streamlit.components.v1 as components

from etapa_01_nucleo.constantes import (
    DEFAULT_TECH_SKETCH,
    ESCOTE_LABELS,
    GARMENT_TYPES,
    LENGTH_OPTIONS,
    PAPER_FORMATS,
    STANDARD_SIZES,
    default_length_cm,
)
from etapa_02_vision_bosquejo.analizador_imagen import (
    analyze_image_and_build_sketch,
    prepare_uploaded_design_image,
)
from etapa_02_vision_bosquejo.analizador_ia import get_api_key
from etapa_02_vision_bosquejo.render_bosquejo import render_flat_sketch_svg
from etapa_03_motor_matriz.exportador_impresion import (
    generate_printable_pdf_bytes,
    render_matrix_svg,
)
from etapa_03_motor_matriz.patronaje_2d import compute_pattern_matrix
from etapa_04_calculadora_insumos.presupuesto_materiales import calculate_materials
from etapa_05_portafolio_mercado.gestor_disenos import load_portfolio, save_portfolio
from etapa_06_bordado.digitalizador_pes import digitize_image_to_pes
from etapa_06_bordado.editor_bordado import (
    apply_editor_changes,
    build_pes_from_design,
    design_from_image,
    design_warnings,
    editor_payload,
    new_design,
)
from etapa_06_bordado.editor_ui import editor_bordado


STEPS = ["Idea", "Bosquejo", "Medidas", "Molde", "Resultado"]
MAX_UPLOAD_BYTES = 12 * 1024 * 1024

MEASURE_GUIDES: Dict[str, tuple] = {
    "pecho":       ("Busto / pecho",    "Rodea el contorno más prominente del busto, horizontalmente."),
    "cintura":     ("Cintura",          "Mide el contorno de la cintura natural, sin apretar."),
    "cadera":      ("Cadera",           "Mide por la parte más prominente de cadera y glúteos."),
    "espalda":     ("Largo de espalda", "Desde la base del cuello hasta la cintura."),
    "hombro":      ("Ancho de hombro",  "Desde la base lateral del cuello hasta el extremo del hombro."),
    "brazo":       ("Contorno de brazo","Rodea la parte más ancha del brazo con holgura cómoda."),
    "entrepierna": ("Entrepierna",      "Desde la unión de las piernas hasta el tobillo, interior."),
    "largo_prenda":("Largo de prenda",  "Desde el hombro alto hasta el largo deseado."),
    "largo_manga": ("Largo de manga",   "Desde el hombro hasta la muñeca, brazo levemente flexionado."),
    "holgura":     ("Holgura",          "Diferencia añadida para movimiento y comodidad."),
}


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def _fmt(value: float) -> str:
    return f"${int(round(value)):,}".replace(",", ".")


def _new_transfer_code(portfolio: List[Dict[str, Any]]) -> str:
    existing = {str(item.get("codigo_traspaso", "")).upper() for item in portfolio}
    while True:
        code = uuid.uuid4().hex[:8].upper()
        if code not in existing:
            return code


# ---------------------------------------------------------------------------
# Estado de sesión
# ---------------------------------------------------------------------------

def _init_state() -> None:
    defaults = {
        "wizard_page":        0,
        "design_title":       "Mi diseño",
        "garment_type":       "polera",
        "selected_size":      "M",
        "measurements":       dict(STANDARD_SIZES["M"]),
        "loaded_size":        "M",
        "custom_measurements":False,
        "seam_allowance":     1.0,
        "ease_profile":       "Normal",
        "paper_format":       "carta",
        "tech_sketch": {
            **DEFAULT_TECH_SKETCH,
            "prenda":          "polera",
            "escote":          "redondo",
            "manga":           "corta",
            "tiene_botones":   False,
            "tiene_bolsillos": False,
        },
        "portfolio":          None,
        "reference_preview":  None,
        "contour_preview":    None,
        "alternatives":       ["polera", "camisa", "vestido"],
        "materials_result":   None,
        "dark_theme":         False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    if st.session_state.portfolio is None:
        st.session_state.portfolio = load_portfolio()


# ---------------------------------------------------------------------------
# CSS global
# ---------------------------------------------------------------------------

def _inject_css(dark: bool) -> None:
    if dark:
        bg, card, text, muted, border, brd2 = (
            "#0D0B0E", "#1C181F", "#F2EEF3", "#9A8A9E", "#2E2433", "#46364E"
        )
        primary, pri_h, pri_pale, accent = "#FF3D54", "#FF6475", "#2D0B14", "#FF4F67"
        surface, surface2 = "#231F27", "#2A2430"
    else:
        bg, card, text, muted, border, brd2 = (
            "#F9F6F7", "#FFFFFF", "#1A1118", "#72565E", "#EAD8DB", "#D4B4BA"
        )
        primary, pri_h, pri_pale, accent = "#C0002D", "#96001F", "#FFF0F3", "#D63050"
        surface, surface2 = "#FFF6F7", "#F5ECEE"

    st.markdown(f"""<style>
/* ═══════════════════════════════════════════════════════════════
   DESIGN TOKENS
═══════════════════════════════════════════════════════════════ */
:root {{
  --bg:         {bg};
  --card:       {card};
  --text:       {text};
  --muted:      {muted};
  --border:     {border};
  --brd2:       {brd2};
  --primary:    {primary};
  --pri-h:      {pri_h};
  --pri-pale:   {pri_pale};
  --accent:     {accent};
  --surface:    {surface};
  --surface2:   {surface2};
  --r:          12px;
  --r-sm:       8px;
  --r-lg:       20px;
  --shadow:     0 2px 10px rgba(0,0,0,.07);
  --shadow-md:  0 4px 20px rgba(0,0,0,.10);
  --shadow-lg:  0 8px 32px rgba(0,0,0,.14);
  --transition: .18s ease;
}}

/* ═══════════════════════════════════════════════════════════════
   BASE
═══════════════════════════════════════════════════════════════ */
html, body, .stApp,
[data-testid="stAppViewContainer"] {{
  background: var(--bg) !important;
  color: var(--text) !important;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
  font-size: 15px;
  line-height: 1.6;
  overflow-x: hidden;
}}
[data-testid="stHeader"] {{ background: var(--bg) !important; }}
[data-testid="stMainBlockContainer"] {{
  max-width: 1160px;
  min-width: 0;
  box-sizing: border-box;
  padding: 1.25rem 1.5rem 2.5rem;
}}
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {{
  display: none !important;
}}

/* ═══════════════════════════════════════════════════════════════
   TYPOGRAPHY
═══════════════════════════════════════════════════════════════ */
h1, h2, h3, h4 {{
  font-family: Georgia, "Times New Roman", serif !important;
  color: var(--text) !important;
  line-height: 1.25;
  overflow-wrap: anywhere;
}}
h2 {{ font-size: 1.45rem !important; margin-bottom: .5rem; }}
h3 {{ font-size: 1.15rem !important; margin-bottom: .35rem; }}
p, label, li,
[data-testid="stMarkdownContainer"],
[data-testid="stWidgetLabel"],
[data-testid="stCaptionContainer"] {{
  color: var(--text) !important;
  overflow-wrap: anywhere;
}}
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] * {{
  color: var(--muted) !important;
  font-size: .88rem !important;
}}
[data-testid="stWidgetLabel"] p {{ font-weight: 600; }}

/* ═══════════════════════════════════════════════════════════════
   BRAND HEADER
═══════════════════════════════════════════════════════════════ */
.brand-wrap {{
  display: flex;
  align-items: center;
  gap: 1rem;
  padding: 1.2rem 1.5rem;
  margin: 0 0 .75rem;
  border-radius: var(--r-lg);
  background: linear-gradient(120deg, {primary} 0%, #600014 55%, #1A0810 100%);
  box-shadow: var(--shadow-md);
}}
.brand-mark {{
  flex: 0 0 3rem;
  width: 3rem; height: 3rem;
  border-radius: 14px;
  background: rgba(255,255,255,.18);
  display: grid; place-items: center;
  font-size: 1.5rem;
  color: #fff;
  backdrop-filter: blur(4px);
}}
.brand-eyebrow {{
  font-size: .68rem;
  font-weight: 800;
  letter-spacing: .14em;
  text-transform: uppercase;
  color: rgba(255,255,255,.75) !important;
  margin: 0;
}}
.brand-name {{
  font: 700 clamp(1.5rem,3.5vw,2.1rem)/1.1 Georgia, serif;
  color: #fff !important;
  margin: .1rem 0;
}}
.brand-name span {{ color: #FFAAB5 !important; }}
.brand-tagline {{
  font-size: .88rem;
  font-weight: 500;
  color: rgba(255,255,255,.8) !important;
  margin: 0;
}}
.brand-actions {{ margin-left: auto; display: flex; align-items: center; gap: .5rem; }}

/* ═══════════════════════════════════════════════════════════════
   TABS (Moldería / Bordado)
═══════════════════════════════════════════════════════════════ */
[data-testid="stTabs"] {{ gap: 0; }}
[data-testid="stTabBar"] {{
  background: var(--surface) !important;
  border-radius: var(--r) var(--r) 0 0 !important;
  border-bottom: 2px solid var(--border) !important;
  gap: 0;
  padding: 0 .5rem;
}}
button[data-baseweb="tab"] {{
  background: transparent !important;
  border: none !important;
  border-bottom: 3px solid transparent !important;
  border-radius: 0 !important;
  color: var(--muted) !important;
  font-weight: 600;
  font-size: .95rem;
  padding: .75rem 1.25rem !important;
  transition: color var(--transition), border-color var(--transition);
  margin-bottom: -2px;
}}
button[data-baseweb="tab"]:hover {{ color: var(--primary) !important; }}
button[data-baseweb="tab"][aria-selected="true"] {{
  color: var(--primary) !important;
  border-bottom-color: var(--primary) !important;
  background: transparent !important;
}}
[data-testid="stTabPanel"] {{
  background: var(--card);
  border: 1px solid var(--border);
  border-top: none;
  border-radius: 0 0 var(--r) var(--r);
  padding: 1.75rem 1.5rem 1.5rem;
  box-shadow: var(--shadow);
}}

/* ═══════════════════════════════════════════════════════════════
   WIZARD STEPPER
═══════════════════════════════════════════════════════════════ */
.wz-stepper {{
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0;
  padding: 1.5rem 0 1.75rem;
  border-bottom: 1px solid var(--border);
  margin-bottom: 1.75rem;
}}
.wz-step {{ display: flex; flex-direction: column; align-items: center; gap: 7px; flex-shrink: 0; }}
.wz-circle {{
  width: 40px; height: 40px;
  border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-weight: 700; font-size: .9rem;
  transition: all var(--transition);
  position: relative; z-index: 1;
}}
.wz-step.pending .wz-circle {{
  background: var(--bg);
  border: 2px solid var(--border);
  color: var(--muted);
}}
.wz-step.active .wz-circle {{
  background: var(--primary);
  border: 2px solid var(--primary);
  color: #fff;
  box-shadow: 0 0 0 5px var(--pri-pale);
}}
.wz-step.done .wz-circle {{
  background: var(--pri-pale);
  border: 2px solid var(--primary);
  color: var(--primary);
}}
.wz-label {{
  font-size: .7rem;
  font-weight: 700;
  letter-spacing: .06em;
  text-transform: uppercase;
  color: var(--muted);
  white-space: nowrap;
}}
.wz-step.active .wz-label {{ color: var(--primary); }}
.wz-step.done  .wz-label {{ color: var(--text); }}
.wz-line {{
  flex: 1;
  height: 2px;
  background: var(--border);
  min-width: 28px; max-width: 72px;
  margin-bottom: 26px;
  transition: background var(--transition);
}}
.wz-line.done {{ background: var(--primary); }}
.nav-info {{
  text-align: center;
  font-size: .88rem;
  color: var(--muted) !important;
  margin: 0;
  padding-top: .3rem;
}}
.nav-footer {{ margin-top: 2rem; padding-top: 1.5rem; border-top: 1px solid var(--border); }}

/* ═══════════════════════════════════════════════════════════════
   CARDS & CONTAINERS
═══════════════════════════════════════════════════════════════ */
[data-testid="stVerticalBlockBorderWrapper"] {{
  background: var(--card) !important;
  border: 1px solid var(--border) !important;
  border-radius: var(--r) !important;
  box-shadow: var(--shadow) !important;
  padding: 0 !important;
  overflow: hidden;
}}
.section-card {{
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--r);
  padding: 1.25rem 1.5rem;
  box-shadow: var(--shadow);
  margin-bottom: 1rem;
}}
.section-title {{
  font: 600 .8rem/.9 -apple-system, sans-serif;
  letter-spacing: .08em;
  text-transform: uppercase;
  color: var(--muted);
  margin: 0 0 1rem;
  display: flex;
  align-items: center;
  gap: .5rem;
}}
.section-title::after {{
  content: "";
  flex: 1;
  height: 1px;
  background: var(--border);
}}

/* ═══════════════════════════════════════════════════════════════
   GARMENT GALLERY
═══════════════════════════════════════════════════════════════ */
.gallery-wrap [data-testid="stButton"] button {{
  min-height: 72px !important;
  border-radius: var(--r) !important;
  font-size: .88rem !important;
  font-weight: 600 !important;
  line-height: 1.3 !important;
  transition: transform var(--transition), box-shadow var(--transition), border-color var(--transition) !important;
  white-space: normal !important;
}}
.gallery-wrap [data-testid="stButton"] button:not([kind="primary"]) {{
  background: var(--surface) !important;
  border: 1.5px solid var(--border) !important;
  color: var(--text) !important;
}}
.gallery-wrap [data-testid="stButton"] button:not([kind="primary"]):hover {{
  transform: translateY(-2px);
  box-shadow: var(--shadow-md) !important;
  border-color: var(--brd2) !important;
}}
.gallery-wrap [data-testid="stButton"] button[kind="primary"] {{
  background: var(--pri-pale) !important;
  border: 2px solid var(--primary) !important;
  color: var(--primary) !important;
}}

/* ═══════════════════════════════════════════════════════════════
   BUTTONS
═══════════════════════════════════════════════════════════════ */
[data-testid="stButton"] button,
[data-testid="stDownloadButton"] button {{
  min-height: 2.6rem;
  border-radius: var(--r-sm) !important;
  transition: transform var(--transition), box-shadow var(--transition), background var(--transition) !important;
  font-weight: 600 !important;
  font-size: .9rem !important;
  white-space: normal !important;
  line-height: 1.3 !important;
}}
[data-testid="stButton"] button:not([kind="primary"]),
[data-testid="stDownloadButton"] button:not([kind="primary"]) {{
  background: var(--surface) !important;
  color: var(--text) !important;
  border: 1.5px solid var(--border) !important;
}}
[data-testid="stButton"] button:not([kind="primary"]):hover,
[data-testid="stDownloadButton"] button:not([kind="primary"]):hover {{
  border-color: var(--brd2) !important;
  transform: translateY(-1px);
}}
[data-testid="stButton"] button[kind="primary"],
[data-testid="stDownloadButton"] button[kind="primary"] {{
  background: var(--primary) !important;
  color: #fff !important;
  border-color: var(--primary) !important;
}}
[data-testid="stButton"] button[kind="primary"]:hover,
[data-testid="stDownloadButton"] button[kind="primary"]:hover {{
  background: var(--pri-h) !important;
  transform: translateY(-1px);
  box-shadow: 0 6px 18px rgba(0,0,0,.18) !important;
}}
[data-testid="stButton"] button:focus-visible,
[data-testid="stDownloadButton"] button:focus-visible,
input:focus-visible, textarea:focus-visible, select:focus-visible {{
  outline: 3px solid var(--accent) !important;
  outline-offset: 2px;
}}
[data-testid="stFileUploader"] button {{
  min-height: 2.5rem;
  background: var(--primary) !important;
  color: #fff !important;
  border: 1px solid var(--primary) !important;
  border-radius: var(--r-sm) !important;
  white-space: normal !important;
}}
[data-testid="stFileUploader"] button * {{ color: #fff !important; }}

/* ═══════════════════════════════════════════════════════════════
   FORM INPUTS
═══════════════════════════════════════════════════════════════ */
[data-baseweb="input"] input,
[data-baseweb="textarea"] textarea,
[data-baseweb="select"] > div,
[data-testid="stNumberInput"] input,
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea {{
  background: var(--surface) !important;
  color: var(--text) !important;
  border-color: var(--border) !important;
  border-radius: var(--r-sm) !important;
  transition: border-color var(--transition) !important;
}}
[data-baseweb="input"] input:focus,
[data-testid="stNumberInput"] input:focus,
[data-testid="stTextInput"] input:focus {{
  border-color: var(--primary) !important;
  box-shadow: 0 0 0 3px var(--pri-pale) !important;
}}
input::placeholder, textarea::placeholder {{ color: var(--muted) !important; opacity: 1; }}
[data-baseweb="popover"], [data-baseweb="popover"] *,
[role="listbox"], [role="option"] {{
  background: var(--card) !important;
  color: var(--text) !important;
}}
[role="option"]:hover, [role="option"][aria-selected="true"] {{
  background: var(--pri-pale) !important;
  color: var(--primary) !important;
}}

/* ═══════════════════════════════════════════════════════════════
   SIZE SELECTOR CHIPS
═══════════════════════════════════════════════════════════════ */
.size-chips {{ display: flex; gap: .5rem; flex-wrap: wrap; margin-bottom: 1rem; }}
.size-chip {{
  padding: .35rem .9rem;
  border-radius: 999px;
  font-size: .85rem;
  font-weight: 700;
  cursor: pointer;
  border: 2px solid var(--border);
  background: var(--surface);
  color: var(--text);
  transition: all var(--transition);
  user-select: none;
}}
.size-chip.active {{
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}}

/* ═══════════════════════════════════════════════════════════════
   METRICS
═══════════════════════════════════════════════════════════════ */
[data-testid="stMetric"] {{
  background: var(--card) !important;
  border: 1px solid var(--border) !important;
  border-radius: var(--r) !important;
  padding: 1rem 1.25rem !important;
  box-shadow: var(--shadow) !important;
}}
[data-testid="stMetricLabel"] {{ color: var(--muted) !important; font-size: .82rem !important; font-weight: 600 !important; letter-spacing: .04em !important; text-transform: uppercase !important; }}
[data-testid="stMetricValue"] {{ color: var(--text) !important; font-weight: 700 !important; }}

/* ═══════════════════════════════════════════════════════════════
   ALERTS
═══════════════════════════════════════════════════════════════ */
[data-testid="stAlert"] {{
  border-radius: var(--r) !important;
  border-width: 0 0 0 4px !important;
  background: var(--surface2) !important;
}}
[data-testid="stAlert"] * {{ color: var(--text) !important; font-size: .9rem; }}
[data-testid="stAlert"][kind="info"]    {{ border-left-color: var(--accent) !important; }}
[data-testid="stAlert"][kind="success"] {{ border-left-color: #2D6A4F !important; }}
[data-testid="stAlert"][kind="warning"] {{ border-left-color: #856404 !important; }}
[data-testid="stAlert"][kind="error"]   {{ border-left-color: var(--primary) !important; }}

/* ═══════════════════════════════════════════════════════════════
   TABLES
═══════════════════════════════════════════════════════════════ */
[data-testid="stTable"] table {{
  background: var(--card) !important;
  border-radius: var(--r) !important;
  overflow: hidden;
  border-collapse: collapse;
  width: 100%;
}}
[data-testid="stTable"] th {{
  background: var(--surface) !important;
  color: var(--text) !important;
  font-weight: 700;
  font-size: .82rem;
  letter-spacing: .04em;
  text-transform: uppercase;
  padding: .75rem 1rem !important;
  border-bottom: 2px solid var(--border) !important;
}}
[data-testid="stTable"] td {{
  color: var(--text) !important;
  padding: .65rem 1rem !important;
  border-bottom: 1px solid var(--border) !important;
  background: var(--card) !important;
}}
[data-testid="stTable"] tr:last-child td {{ border-bottom: none !important; }}

/* ═══════════════════════════════════════════════════════════════
   EXPANDER
═══════════════════════════════════════════════════════════════ */
[data-testid="stExpander"] {{
  background: var(--card) !important;
  border: 1px solid var(--border) !important;
  border-radius: var(--r) !important;
  box-shadow: var(--shadow) !important;
}}
[data-testid="stExpander"] summary {{
  font-weight: 700 !important;
  font-size: .95rem !important;
  color: var(--text) !important;
  padding: .9rem 1.25rem !important;
}}
[data-testid="stExpander"] summary:hover {{ color: var(--primary) !important; }}
[data-testid="stExpander"] summary::marker {{ color: var(--primary) !important; }}

/* ═══════════════════════════════════════════════════════════════
   FILE UPLOADER
═══════════════════════════════════════════════════════════════ */
[data-testid="stFileUploaderDropzone"] {{
  background: var(--surface) !important;
  border: 2px dashed var(--border) !important;
  border-radius: var(--r) !important;
  transition: border-color var(--transition) !important;
}}
[data-testid="stFileUploaderDropzone"]:hover {{
  border-color: var(--primary) !important;
}}

/* ═══════════════════════════════════════════════════════════════
   THREAD TIMELINE (bordado)
═══════════════════════════════════════════════════════════════ */
.thread-timeline {{ display: flex; flex-direction: column; gap: .5rem; margin: .75rem 0; }}
.thread-row {{
  display: flex;
  align-items: center;
  gap: .75rem;
  padding: .6rem 1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
}}
.thread-swatch {{
  width: 28px; height: 28px;
  border-radius: 50%;
  border: 2px solid rgba(0,0,0,.1);
  flex-shrink: 0;
}}
.thread-step-num {{
  font-weight: 800;
  font-size: .78rem;
  color: var(--muted);
  letter-spacing: .04em;
  min-width: 56px;
}}
.thread-hex {{
  font-family: "SF Mono", "Fira Code", monospace;
  font-size: .82rem;
  color: var(--text);
  flex: 1;
}}
.thread-stat {{
  font-size: .82rem;
  color: var(--muted);
  white-space: nowrap;
}}

/* ═══════════════════════════════════════════════════════════════
   PREVIEW SKETCH FRAME
═══════════════════════════════════════════════════════════════ */
.sketch-frame {{
  background: var(--surface2);
  border: 1px solid var(--border);
  border-radius: var(--r);
  padding: 1rem;
  display: flex;
  justify-content: center;
  align-items: flex-start;
}}

/* ═══════════════════════════════════════════════════════════════
   PROGRESS BAR
═══════════════════════════════════════════════════════════════ */
[data-testid="stProgressBar"] > div > div {{ background: var(--primary) !important; }}

/* ═══════════════════════════════════════════════════════════════
   EMBROIDERY WORKFLOW STEPS
═══════════════════════════════════════════════════════════════ */
.emb-wf-wrap {{
  display: flex; gap: .75rem; margin: .75rem 0 1.5rem; flex-wrap: wrap;
}}
.emb-wf-card {{
  flex: 1; min-width: 120px;
  padding: 1rem .85rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--r);
  text-align: center;
  transition: box-shadow var(--transition), border-color var(--transition);
}}
.emb-wf-card:hover {{
  border-color: var(--brd2);
  box-shadow: var(--shadow-md);
}}
.emb-wf-num {{
  width: 2.1rem; height: 2.1rem; border-radius: 50%;
  background: var(--primary); color: #fff;
  font-weight: 800; font-size: .9rem;
  display: flex; align-items: center; justify-content: center;
  margin: 0 auto .6rem;
}}
.emb-wf-title {{
  font-weight: 700; font-size: .86rem; color: var(--text) !important; margin-bottom: .3rem;
}}
.emb-wf-desc {{
  font-size: .75rem; color: var(--muted) !important; line-height: 1.4;
}}

/* ═══════════════════════════════════════════════════════════════
   OPERATOR STEP CARDS
═══════════════════════════════════════════════════════════════ */
.op-step {{
  display: flex; align-items: flex-start; gap: .9rem;
  padding: .9rem 1.1rem;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--r-sm);
  margin-bottom: .5rem;
}}
.op-step.highlight {{ border-left: 3px solid var(--primary); }}
.op-num {{
  width: 2.1rem; height: 2.1rem; border-radius: 50%;
  background: var(--pri-pale); border: 2px solid var(--primary);
  color: var(--primary);
  font-weight: 800; font-size: .85rem;
  display: flex; align-items: center; justify-content: center;
  flex-shrink: 0; margin-top: .05rem;
}}
.op-num.done {{
  background: var(--primary); color: #fff; border-color: var(--primary);
}}
.op-body {{ flex: 1; min-width: 0; }}
.op-title {{
  font-weight: 700; font-size: .9rem;
  color: var(--text) !important; margin: 0 0 .2rem;
}}
.op-action {{ font-size: .85rem; color: var(--text) !important; margin: 0 0 .4rem; line-height: 1.5; }}
.op-stats {{
  display: flex; flex-wrap: wrap; gap: .35rem .9rem;
  font-size: .78rem; color: var(--muted) !important;
}}
.op-badge {{
  background: var(--pri-pale); color: var(--primary) !important;
  border-radius: 999px; padding: .1rem .6rem;
  font-weight: 700; font-size: .75rem; display: inline-block;
}}

/* ═══════════════════════════════════════════════════════════════
   RADIO / CHECKBOX / TOGGLE
═══════════════════════════════════════════════════════════════ */
[data-testid="stRadio"] *,
[data-testid="stCheckbox"] *,
[data-testid="stToggle"] * {{ color: var(--text) !important; }}

/* ═══════════════════════════════════════════════════════════════
   RESPONSIVE
═══════════════════════════════════════════════════════════════ */
@media (max-width: 768px) {{
  [data-testid="stMainBlockContainer"] {{ padding: .75rem .6rem 2rem; }}
  [data-testid="stTabPanel"] {{ padding: 1rem .75rem; }}
  .brand-wrap {{ padding: .9rem; gap: .65rem; border-radius: var(--r); }}
  .brand-mark {{ width: 2.6rem; height: 2.6rem; flex-basis: 2.6rem; font-size: 1.3rem; border-radius: 10px; }}
  .brand-name {{ font-size: 1.3rem !important; }}
  .brand-tagline {{ font-size: .78rem !important; }}
  .wz-stepper {{ padding: 1rem 0 1.25rem; overflow-x: auto; justify-content: flex-start; }}
  .wz-line {{ min-width: 16px; max-width: 36px; }}
  .wz-label {{ font-size: .65rem; }}
  [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; gap: .5rem; }}
  [data-testid="column"] {{ min-width: calc(50% - .4rem) !important; flex: 1 1 calc(50% - .4rem) !important; }}
}}
@media (max-width: 480px) {{
  [data-testid="column"] {{ min-width: 100% !important; flex: 1 1 100% !important; }}
  .wz-stepper {{ gap: 0; }}
  h2 {{ font-size: 1.2rem !important; }}
}}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ transition: none !important; animation: none !important; scroll-behavior: auto !important; }}
}}
</style>""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

def _render_header() -> None:
    st.markdown("""
    <header class="brand-wrap">
      <div class="brand-mark" aria-hidden="true">✂</div>
      <div>
        <p class="brand-eyebrow">Moldería · Bordado · Confección</p>
        <div class="brand-name">Costuras <span>Loreto</span></div>
        <p class="brand-tagline">De tu idea a un molde 1:1 o matriz de bordado · cm · CLP</p>
      </div>
    </header>
    """, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Stepper
# ---------------------------------------------------------------------------

def _build_stepper_html(current: int) -> str:
    items = []
    for i, name in enumerate(STEPS):
        cls = "done" if i < current else ("active" if i == current else "pending")
        num = "✓" if i < current else str(i + 1)
        items.append(f"""
        <div class="wz-step {cls}">
          <div class="wz-circle">{num}</div>
          <div class="wz-label">{name}</div>
        </div>""")
        if i < len(STEPS) - 1:
            line_cls = "done" if i < current else ""
            items.append(f'<div class="wz-line {line_cls}"></div>')
    return f'<nav class="wz-stepper" aria-label="Pasos del diseño">{"".join(items)}</nav>'


def _render_nav(page: int) -> None:
    st.markdown('<div class="nav-footer">', unsafe_allow_html=True)
    col_b, col_i, col_f = st.columns([2, 5, 2])
    with col_b:
        if page > 0:
            if st.button("← Volver", key="nav_back", use_container_width=True):
                st.session_state.wizard_page = page - 1
                st.rerun()
    with col_i:
        st.markdown(
            f'<p class="nav-info">Paso {page + 1} de {len(STEPS)} · <strong>{STEPS[page]}</strong></p>',
            unsafe_allow_html=True,
        )
    with col_f:
        if page < len(STEPS) - 1:
            if st.button("Continuar →", key="nav_fwd", type="primary", use_container_width=True):
                st.session_state.wizard_page = page + 1
                st.rerun()
    st.markdown('</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Helpers del bosquejo
# ---------------------------------------------------------------------------

def _render_measure_diagram(highlight: str) -> str:
    positions = {
        "pecho": (111, 84), "cintura": (111, 113), "cadera": (111, 145),
        "espalda": (111, 58), "hombro": (86, 47), "brazo": (58, 84),
        "entrepierna": (111, 198), "largo_prenda": (142, 113),
        "largo_manga": (47, 125), "holgura": (161, 84),
    }
    x, y = positions.get(highlight, (111, 84))
    return (
        '<svg viewBox="0 0 220 230" role="img" aria-label="Diagrama de medidas" '
        'style="width:100%;max-width:200px;">'
        '<path d="M92 32 Q111 21 130 32 L152 47 L170 78 L151 88 L141 66 L145 164 '
        'L133 216 L114 216 L111 151 L107 216 L88 216 L78 164 L81 66 L69 88 L50 78 '
        'L70 47 Z" fill="#FAFAFA" stroke="#333" stroke-width="1.8"/>'
        f'<circle cx="{x}" cy="{y}" r="9" fill="#C0002D" stroke="white" stroke-width="2.5"/>'
        '</svg>'
    )


def _adapt_sketch_to_garment(sketch: Dict[str, Any], garment: str) -> None:
    presets = {
        "polera":           ("redondo", "corta",      False, False, False, False),
        "camisa":           ("camisero","larga",       True,  False, True,  True),
        "blusa_envolvente": ("v",        "sin_mangas", False, False, False, False),
        "vestido":          ("redondo", "corta",       False, True,  False, True),
        "falda":            ("redondo", "sin_mangas",  False, True,  True,  False),
        "pantalon":         ("redondo", "sin_mangas",  False, True,  True,  False),
        "pantalon_palazzo": ("redondo", "sin_mangas",  False, True,  True,  False),
        "short":            ("redondo", "sin_mangas",  False, True,  True,  False),
        "chaleco":          ("v",        "sin_mangas", True,  False, True,  False),
        "delantal":         ("redondo", "sin_mangas",  False, False, True,  False),
        "bolso":            ("redondo", "sin_mangas",  False, True,  True,  False),
        "chaqueta":         ("camisero","larga",       True,  False, True,  True),
        "terno":            ("camisero","larga",       True,  False, True,  True),
        "conjunto":         ("redondo", "larga",       False, False, True,  False),
    }
    escote, manga, botones, cierre, bolsillos, pinzas = presets[garment]
    sketch.update({
        "prenda": garment, "escote": escote, "manga": manga,
        "tiene_botones": botones, "tiene_cierre": cierre,
        "tiene_bolsillos": bolsillos, "tiene_pinzas": pinzas,
        "tiene_pliegues": garment == "falda",
    })
    if garment == "terno":
        sketch["componentes"] = ["chaqueta", "pantalon"]
    elif garment == "conjunto":
        sketch["componentes"] = ["blusa_envolvente", "pantalon_palazzo"]


def _select_gallery_garment(garment: str) -> None:
    _adapt_sketch_to_garment(st.session_state.tech_sketch, garment)
    st.session_state.garment_type = garment


# ---------------------------------------------------------------------------
# Paso 1 — Idea
# ---------------------------------------------------------------------------

def _idea_step() -> None:
    st.markdown("## 💡 ¿Qué quieres confeccionar?")
    st.session_state.design_title = st.text_input(
        "Nombre del diseño", st.session_state.design_title, key="design_title_inp"
    )

    upload = st.file_uploader(
        "Sube una imagen de referencia (opcional)",
        type=["png", "jpg", "jpeg", "webp", "bmp", "pdf"],
        help="Máximo 12 MB. Se analiza automáticamente para sugerir la prenda.",
        key="idea_upload",
    )

    if upload is not None:
        file_bytes = upload.getvalue()
        if len(file_bytes) > MAX_UPLOAD_BYTES:
            st.error("El archivo supera 12 MB.")
        else:
            api_key = get_api_key(st.secrets)
            if api_key:
                st.caption("🤖 Reconocimiento con IA activado: reconoce cualquier prenda, terno, "
                           "conjunto o disfraz en fotos y dibujos.")
            else:
                st.caption("🔎 Reconocimiento local (sin IA). Para reconocer cualquier prenda o "
                           "disfraz con IA, agrega ANTHROPIC_API_KEY en .streamlit/secrets.toml.")
            if st.button("Analizar imagen y proponer prenda", type="primary"):
                with st.spinner("Analizando con IA…" if api_key else "Analizando…"):
                    try:
                        img_b = prepare_uploaded_design_image(file_bytes, upload.name)
                        sketch, contour = analyze_image_and_build_sketch(
                            img_b, st.session_state.garment_type, api_key=api_key
                        )
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state.tech_sketch = sketch
                        st.session_state.garment_type = sketch["prenda"]
                        st.session_state.alternatives = sketch.get("alternativas_prenda", [sketch["prenda"]])
                        st.session_state.reference_preview = img_b
                        st.session_state.contour_preview = contour
                        if sketch.get("aviso_ia"):
                            st.warning(sketch["aviso_ia"], icon="⚠️")
                        nombre = GARMENT_TYPES.get(sketch["prenda"], {}).get("nombre", sketch["prenda"])
                        piezas = ", ".join(
                            GARMENT_TYPES[c]["nombre"] for c in sketch.get("componentes") or []
                            if c in GARMENT_TYPES
                        )
                        st.success(
                            f"Análisis listo: {nombre}" + (f" ({piezas})" if piezas else "")
                            + ". Revisa el bosquejo en el paso 2."
                        )
                        if sketch.get("accesorios_sin_molde"):
                            st.info("Sin molde en el sistema (hazlos aparte): "
                                    + ", ".join(sketch["accesorios_sin_molde"]), icon="🧩")
        return

    # --- Galería de prendas ---
    st.markdown("### Selecciona la prenda")
    selected = st.session_state.garment_type

    col_gallery, col_preview = st.columns([3, 2], gap="large")

    with col_gallery:
        st.markdown('<div class="gallery-wrap">', unsafe_allow_html=True)
        garment_items = list(GARMENT_TYPES.items())
        for start in range(0, len(garment_items), 3):
            cols = st.columns(3, gap="small")
            for col, (garment, details) in zip(cols, garment_items[start:start + 3]):
                label = f"{details['icono']}\n{details['nombre']}"
                btn_type = "primary" if garment == selected else "secondary"
                col.button(
                    label, key=f"gal_{garment}", type=btn_type,
                    use_container_width=True,
                    on_click=_select_gallery_garment, args=(garment,),
                )
        st.markdown('</div>', unsafe_allow_html=True)

    with col_preview:
        st.markdown(f"**{GARMENT_TYPES[selected]['nombre']}**")
        st.caption(GARMENT_TYPES[selected].get("descripcion", ""))
        st.markdown(
            f'<div class="sketch-frame">{render_flat_sketch_svg(st.session_state.tech_sketch)}</div>',
            unsafe_allow_html=True,
        )
        if selected in ("terno", "conjunto"):
            st.caption("El conjunto incluye varias piezas. Puedes ajustarlas en el paso Bosquejo.")


# ---------------------------------------------------------------------------
# Paso 2 — Bosquejo técnico
# ---------------------------------------------------------------------------

def _sketch_step() -> None:
    st.markdown("## ✏️ Bosquejo técnico")
    st.info("El análisis es orientativo: revisa y corrige antes de generar el molde.", icon="ℹ️")

    sketch = st.session_state.tech_sketch
    candidates = list(dict.fromkeys(st.session_state.alternatives + list(GARMENT_TYPES)))
    previous = st.session_state.garment_type

    col_prev, col_ctrl = st.columns([2, 3], gap="large")

    with col_prev:
        if st.session_state.reference_preview:
            st.image(st.session_state.reference_preview, caption="Imagen de referencia", use_container_width=True)
        st.markdown(
            f'<div class="sketch-frame">{render_flat_sketch_svg(sketch)}</div>',
            unsafe_allow_html=True,
        )
        st.caption(sketch.get("resumen_analisis", "Bosquejo editable."))

        if st.session_state.reference_preview:
            ranked = list(dict.fromkeys(st.session_state.alternatives))[:4]
            conf = int(sketch.get("confianza", 60))
            if ranked:
                cols = st.columns(len(ranked))
                for rank, (col, candidate) in enumerate(zip(cols, ranked)):
                    score = max(15, conf - rank * 14)
                    col.metric(GARMENT_TYPES[candidate]["nombre"], f"{score}%")
        else:
            st.caption("Selección manual: sin porcentaje de detección.")

    with col_ctrl:
        selected = st.selectbox(
            "Prenda",
            candidates,
            index=candidates.index(st.session_state.garment_type),
            format_func=lambda k: GARMENT_TYPES[k]["nombre"],
            key="sketch_garment_sel",
        )
        if selected != previous:
            _adapt_sketch_to_garment(sketch, selected)
        st.session_state.garment_type = selected
        sketch["prenda"] = selected

        # Conjunto
        if selected in ("terno", "conjunto"):
            comp_opts = (
                ["chaqueta", "pantalon", "chaleco"]
                if selected == "terno"
                else [k for k in GARMENT_TYPES if k not in ("terno", "conjunto")]
            )
            defaults = ["chaqueta", "pantalon"] if selected == "terno" else ["blusa_envolvente", "pantalon_palazzo"]
            current_comp = [c for c in sketch.get("componentes", defaults) if c in comp_opts] or defaults
            sketch["componentes"] = st.multiselect(
                "Piezas del conjunto",
                comp_opts, default=current_comp,
                format_func=lambda k: GARMENT_TYPES[k]["nombre"],
                key=f"comps_{selected}",
            )
            if not sketch["componentes"]:
                st.warning("Selecciona al menos una pieza.")
                sketch["componentes"] = defaults
            st.caption("Se generará una matriz única con todas las piezas seleccionadas.")

        # Silueta
        if selected == "vestido":
            siluetas = {"Evasé": "evase", "Recto": "recta", "Ajustado": "ajustada", "Amplio": "oversize"}
            current_sil = next(
                (i for i, v in enumerate(siluetas.values()) if v == sketch.get("silueta")), 0
            )
            choice = st.radio("Corte del vestido", list(siluetas), index=current_sil,
                              horizontal=True, key="vestido_sil")
            sketch["silueta"] = siluetas[choice]
        elif selected not in ("bolso", "delantal", "terno", "conjunto"):
            opts_sil = ["recta", "ajustada", "evase", "oversize"]
            sketch["silueta"] = st.selectbox(
                "Silueta", opts_sil,
                index=opts_sil.index(sketch.get("silueta", "recta")),
                key="silueta_sel",
            )

        # Escote / manga
        if selected in ("polera", "camisa", "vestido", "chaqueta", "chaleco"):
            opts_esc = ["redondo", "v", "camisero", "alto", "halter", "corazon"]
            if sketch.get("escote") not in opts_esc:
                sketch["escote"] = "redondo"
            opts_man = ["sin_mangas", "corta", "tres_cuartos", "larga", "abullonada"]
            c1, c2 = st.columns(2)
            sketch["escote"] = c1.selectbox(
                "Escote", opts_esc,
                index=opts_esc.index(sketch.get("escote", "redondo")),
                format_func=lambda k: ESCOTE_LABELS.get(k, k),
                key="escote_sel",
            )
            sketch["manga"] = c2.selectbox(
                "Manga", opts_man,
                index=opts_man.index(sketch.get("manga", "larga")),
                key="manga_sel",
            )

        # Largo de vestido / falda (corto, midi, largo)
        if selected in ("vestido", "falda"):
            opts_len = list(LENGTH_OPTIONS)
            if sketch.get("largo_categoria") not in opts_len:
                sketch["largo_categoria"] = "cadera" if selected == "falda" else "midi"
            new_len = st.selectbox(
                "Largo", opts_len,
                index=opts_len.index(sketch["largo_categoria"]),
                format_func=lambda k: LENGTH_OPTIONS[k],
                key=f"largo_sel_{selected}",
            )
            if new_len != sketch.get("largo_categoria"):
                sketch.pop("largo_vestido_cm", None)
                sketch.pop("largo_falda_cm", None)
            sketch["largo_categoria"] = new_len

        # Opciones adicionales
        opts_grid = st.columns(2)
        idx = 0
        if selected in ("camisa", "chaqueta", "chaleco"):
            sketch["tiene_botones"] = opts_grid[idx % 2].checkbox("Botones", value=bool(sketch.get("tiene_botones")), key="cb_bot")
            idx += 1
        if selected in ("vestido", "falda", "pantalon", "short", "bolso"):
            sketch["tiene_cierre"] = opts_grid[idx % 2].checkbox("Cierre", value=bool(sketch.get("tiene_cierre")), key="cb_cier")
            idx += 1
        if selected in ("vestido", "falda"):
            sketch["tiene_abertura"] = opts_grid[idx % 2].checkbox("Abertura (tajo)", value=bool(sketch.get("tiene_abertura")), key="cb_abert")
            idx += 1
        if selected in ("camisa", "chaqueta", "chaleco", "pantalon", "short", "delantal", "bolso"):
            sketch["tiene_bolsillos"] = opts_grid[idx % 2].checkbox("Bolsillos", value=bool(sketch.get("tiene_bolsillos")), key="cb_bols")
            idx += 1
        if selected not in ("terno", "conjunto"):
            sketch["tiene_pinzas"] = opts_grid[idx % 2].checkbox("Pinzas", value=bool(sketch.get("tiene_pinzas")), key="cb_pinzas")
            idx += 1
            sketch["corte_princesa"] = opts_grid[idx % 2].checkbox("Corte princesa", value=bool(sketch.get("corte_princesa")), key="cb_princesa")


# ---------------------------------------------------------------------------
# Paso 3 — Medidas
# ---------------------------------------------------------------------------

def _measurements_step() -> None:
    st.markdown("## 📏 Medidas")

    sizes = list(STANDARD_SIZES)
    selected_size = st.session_state.selected_size

    # Selector de talla como chips HTML + selectbox oculto
    chip_html = '<div class="size-chips">'
    for s in sizes:
        active = "active" if s == selected_size else ""
        chip_html += f'<span class="size-chip {active}">{s}</span>'
    chip_html += "</div>"
    st.markdown(chip_html, unsafe_allow_html=True)

    new_size = st.selectbox(
        "Talla base", sizes,
        index=sizes.index(selected_size),
        key="size_select",
        label_visibility="collapsed",
    )
    if new_size != st.session_state.loaded_size:
        st.session_state.selected_size = new_size
        st.session_state.measurements = dict(STANDARD_SIZES[new_size])
        st.session_state.loaded_size = new_size

    measurements = st.session_state.measurements
    st.session_state.custom_measurements = st.checkbox(
        "Personalizar medidas", value=st.session_state.custom_measurements, key="custom_meas_cb"
    )

    if st.session_state.custom_measurements:
        guided_names = [info[0] for info in MEASURE_GUIDES.values()]
        col_diag, col_inp = st.columns([1, 2], gap="large")

        with col_diag:
            selected_name = st.selectbox("Resaltar medida", guided_names, key="highlight_sel")
            highlighted = next(k for k, v in MEASURE_GUIDES.items() if v[0] == selected_name)
            st.markdown(
                f'<div style="display:flex;justify-content:center;">'
                f'{_render_measure_diagram(highlighted)}</div>',
                unsafe_allow_html=True,
            )
            st.caption(MEASURE_GUIDES[highlighted][1])

        with col_inp:
            for key, (label, guide) in MEASURE_GUIDES.items():
                min_v = 0.0 if key == "holgura" else 10.0
                max_v = 30.0 if key == "holgura" else 200.0
                measurements[key] = st.number_input(
                    f"{label} (cm)",
                    min_value=min_v, max_value=max_v,
                    value=float(measurements.get(key, 0.0)),
                    step=0.5, help=guide, key=f"meas_{key}",
                )
    else:
        c1, c2, c3 = st.columns(3)
        pairs = list(MEASURE_GUIDES.items())
        for i, (key, (label, _)) in enumerate(pairs):
            col = [c1, c2, c3][i % 3]
            col.metric(label, f"{measurements.get(key, 0):.1f} cm")
        st.caption("Medidas de referencia para la talla seleccionada. Activa la casilla de arriba para personalizar.")

    # Validaciones
    if measurements["cintura"] >= measurements["pecho"] or measurements["cintura"] >= measurements["cadera"]:
        st.warning("⚠ Cintura igual o mayor que busto/cadera — revisa los datos.", icon="⚠️")
    if 0 < measurements.get("largo_manga", 0) < 15:
        st.warning("⚠ Largo de manga muy corto. Confirma la medida.", icon="⚠️")

    # Largo del vestido / falda según el largo elegido en el bosquejo
    garment_now = st.session_state.garment_type
    if garment_now in ("vestido", "falda"):
        sk = st.session_state.tech_sketch
        key_len = "largo_vestido_cm" if garment_now == "vestido" else "largo_falda_cm"
        cat = sk.get("largo_categoria", "midi")
        suggested = default_length_cm(measurements, garment_now, cat)
        st.markdown("#### Largo de la prenda")
        lc1, lc2 = st.columns([2, 3])
        sk[key_len] = lc1.number_input(
            "Largo del vestido (cm)" if garment_now == "vestido" else "Largo de la falda (cm)",
            30.0, 200.0, float(sk.get(key_len, suggested)), step=0.5,
            key=f"inp_{key_len}",
        )
        lc2.caption(
            f"{LENGTH_OPTIONS.get(cat, cat)} · sugerido {suggested:.1f} cm "
            + ("medido desde el hombro alto hasta el ruedo." if garment_now == "vestido"
               else "medido desde la cintura hasta el ruedo.")
            + (" El cuerpo strapless se corta 10 cm bajo el hombro y lleva tirantes aparte."
               if garment_now == "vestido" and sk.get("escote") == "corazon" else "")
        )

    # Largos independientes para conjunto
    if st.session_state.garment_type == "conjunto":
        st.markdown("#### Largos del conjunto")
        lc1, lc2 = st.columns(2)
        st.session_state.tech_sketch["largo_top_cm"] = lc1.number_input(
            "Largo del top (cm)", 25.0, 120.0,
            float(st.session_state.tech_sketch.get("largo_top_cm", 65.0)), step=0.5,
        )
        default_outseam = float(st.session_state.tech_sketch.get(
            "largo_exterior_pantalon_cm", measurements.get("entrepierna", 78.0) + 25.0,
        ))
        st.session_state.tech_sketch["largo_exterior_pantalon_cm"] = lc2.number_input(
            "Largo exterior del pantalón (cm)", 60.0, 150.0, default_outseam, step=0.5,
        )


def _pdf_pages_as_print_html(pdf_bytes: bytes) -> str:
    """Convierte cada hoja del PDF en SVG vectorial con su tamaño real en cm.
    Imprimir este HTML conserva la escala 1:1 y, a diferencia del visor de PDF,
    el navegador permite lanzar la impresión desde la propia página."""
    import pymupdf

    pages = []
    size_css = "21.59cm 27.94cm"
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for index, page in enumerate(doc):
            w_cm = page.rect.width / 72 * 2.54
            h_cm = page.rect.height / 72 * 2.54
            if index == 0:
                size_css = f"{w_cm:.2f}cm {h_cm:.2f}cm"
            svg = page.get_svg_image(text_as_path=True)
            pages.append(
                f'<div class="pg" style="width:{w_cm:.2f}cm;height:{h_cm:.2f}cm">{svg}</div>'
            )
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Molde 1:1</title>"
        f"<style>@page{{size:{size_css};margin:0}}html,body{{margin:0;padding:0;background:#fff}}"
        ".pg{overflow:hidden;page-break-after:always;break-after:page}"
        ".pg:last-child{page-break-after:auto;break-after:auto}"
        ".pg svg{display:block;width:100%;height:100%}</style></head><body>"
        + "".join(pages) + "</body></html>"
    )


def _render_print_controls(pdf_bytes: bytes, key: str) -> None:
    """Botón que abre el cuadro de impresión del navegador con el molde 1:1, sin
    descargar nada. Alternativa: abrir el PDF en una pestaña nueva."""
    pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
    try:
        print_html = _pdf_pages_as_print_html(pdf_bytes)
    except Exception:
        print_html = ""
    html_b64 = base64.b64encode(print_html.encode("utf-8")).decode("ascii")
    html_print = f"""
<div style="font-family:system-ui,sans-serif;display:flex;gap:10px;flex-wrap:wrap">
  <button id="pr_{key}" style="flex:1;min-width:180px;padding:11px 14px;border:none;border-radius:8px;
     background:#8C1D2C;color:#fff;font-weight:700;font-size:14px;cursor:pointer">
     🖨 Imprimir molde</button>
  <button id="op_{key}" style="flex:1;min-width:180px;padding:11px 14px;border:1px solid #8C1D2C;
     border-radius:8px;background:#fff;color:#8C1D2C;font-weight:600;font-size:14px;cursor:pointer">
     Abrir PDF en pestaña nueva</button>
</div>
<p id="msg_{key}" style="font:12px system-ui,sans-serif;color:#6b5f55;margin:8px 2px 0"></p>
<script>
(function() {{
  function fromB64(b64, type) {{
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return URL.createObjectURL(new Blob([bytes], {{type: type}}));
  }}
  const pdfUrl = fromB64("{pdf_b64}", "application/pdf");
  const htmlB64 = "{html_b64}";
  const msg = document.getElementById("msg_{key}");
  function openTab() {{
    const w = window.open(pdfUrl, "_blank");
    msg.textContent = w ? "PDF abierto en otra pestaña: imprime con Ctrl+P a escala 100 % (tamaño real)."
                        : "El navegador bloqueó la ventana. Usa «Descargar PDF» e imprímelo desde el archivo.";
  }}
  document.getElementById("pr_{key}").onclick = function() {{
    if (!htmlB64) {{ openTab(); return; }}
    msg.textContent = "Preparando las hojas…";
    let frame = document.getElementById("frame_{key}");
    if (frame) frame.remove();
    frame = document.createElement("iframe");
    frame.id = "frame_{key}";
    frame.style.cssText = "position:fixed;right:0;bottom:0;width:1px;height:1px;border:0;opacity:0";
    frame.onload = function() {{
      setTimeout(function() {{
        try {{
          frame.contentWindow.focus();
          frame.contentWindow.print();
          msg.textContent = "Si no se abrió el cuadro de impresión, usa «Abrir PDF en pestaña nueva». "
                          + "Imprime a escala 100 % / tamaño real y mide el cuadrado de 5 × 5 cm.";
        }} catch (e) {{
          openTab();
        }}
      }}, 300);
    }};
    frame.src = fromB64(htmlB64, "text/html");
    document.body.appendChild(frame);
  }};
  document.getElementById("op_{key}").onclick = openTab;
}})();
</script>
"""
    components.html(html_print, height=92)

# ---------------------------------------------------------------------------
# Paso 4 — Molde
# ---------------------------------------------------------------------------

def _pattern_step() -> None:
    st.markdown("## 🗂️ Ajustes del molde")

    c1, c2, c3 = st.columns(3, gap="medium")
    with c1:
        st.session_state.seam_allowance = st.number_input(
            "Margen de costura (cm)", 0.0, 5.0,
            float(st.session_state.seam_allowance), step=0.5,
        )
    with c2:
        ease = st.selectbox("Holgura", ["Ceñido", "Normal", "Amplio"], index=1)
        st.session_state.measurements["holgura"] = {"Ceñido": 2.0, "Normal": 5.0, "Amplio": 10.0}[ease]
    with c3:
        st.session_state.paper_format = st.selectbox(
            "Papel", list(PAPER_FORMATS),
            index=list(PAPER_FORMATS).index(st.session_state.paper_format),
            format_func=lambda k: PAPER_FORMATS[k]["nombre"],
        )

    matrix = compute_pattern_matrix(
        st.session_state.garment_type,
        st.session_state.measurements,
        st.session_state.seam_allowance,
        st.session_state.paper_format,
        st.session_state.tech_sketch,
    )

    st.markdown("---")
    m1, m2, m3 = st.columns(3, gap="medium")
    m1.metric("Piezas generadas", len(matrix["pieces"]))
    m2.metric("Hojas de impresión", matrix["total_sheets"])
    m3.metric("Formato", PAPER_FORMATS[st.session_state.paper_format]["id"].upper())

    # Lista de piezas
    with st.expander("Ver detalle de piezas", expanded=False):
        for piece in matrix["pieces"]:
            pc, pw = st.columns([3, 1])
            pc.markdown(f"**{piece['nombre']}**  ·  {piece['width_cm']} × {piece['height_cm']} cm")
            pw.caption(f"{piece['cut_qty']}")

    # SVG preview
    st.markdown("#### Vista previa del pliego")
    svg = render_matrix_svg(matrix, st.session_state.seam_allowance, st.session_state.tech_sketch)
    st.markdown(svg, unsafe_allow_html=True)

    fname = re.sub(r"[^A-Za-z0-9_-]+", "_", st.session_state.design_title.strip()).strip("_") or "molde"
    st.download_button(
        "⬇ Exportar pliego SVG",
        data=svg.encode("utf-8"),
        file_name=f"{fname}.svg",
        mime="image/svg+xml",
    )

    # Imprimir directamente desde la página (PDF 1:1 por hojas)
    st.markdown("#### 🖨 Imprimir el molde")
    pdf_bytes = generate_printable_pdf_bytes(
        st.session_state.design_title,
        st.session_state.selected_size,
        st.session_state.seam_allowance,
        matrix,
        st.session_state.tech_sketch,
    )
    if pdf_bytes:
        _render_print_controls(pdf_bytes, "molde")
        st.caption(
            f"{matrix['total_sheets']} hojas {PAPER_FORMATS[st.session_state.paper_format]['id'].upper()}. "
            "Imprime a escala 100 % / tamaño real y verifica el cuadro de calibración con una regla "
            "antes de unir las hojas."
        )
    else:
        st.error("PDF no disponible. Verifica las dependencias en requirements.txt.")


# ---------------------------------------------------------------------------
# Paso 5 — Resultado
# ---------------------------------------------------------------------------

def _result_step() -> None:
    st.markdown("## 📄 PDF, insumos y portafolio")

    matrix = compute_pattern_matrix(
        st.session_state.garment_type,
        st.session_state.measurements,
        st.session_state.seam_allowance,
        st.session_state.paper_format,
        st.session_state.tech_sketch,
    )
    pdf_bytes = generate_printable_pdf_bytes(
        st.session_state.design_title,
        st.session_state.selected_size,
        st.session_state.seam_allowance,
        matrix,
        st.session_state.tech_sketch,
    )

    with st.container(border=True):
        if pdf_bytes:
            fname = re.sub(r"[^A-Za-z0-9_-]+", "_", st.session_state.design_title.strip()).strip("_") or "molde"
            st.download_button(
                "⬇ Descargar PDF 1:1",
                data=pdf_bytes,
                file_name=f"{fname}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )
            _render_print_controls(pdf_bytes, "resultado")
            st.caption("Imprime al 100% / tamaño real. No ajustar a la página.")
        else:
            st.error("PDF no disponible. Verifica las dependencias en requirements.txt.")
        st.warning("Realiza una prueba en tela de descarte antes de cortar la tela definitiva.", icon="⚠️")

    # Calculadora de insumos
    with st.expander("🧮 Calculadora de insumos y presupuesto (CLP)", expanded=True):
        fw = st.selectbox("Ancho de tela (cm)", [110, 140, 150], index=2)
        waste = st.slider("Merma / encogimiento (%)", 0, 30, 10)
        p1, p2, p3 = st.columns(3)
        prices = {
            "tela":      p1.number_input("Tela ($/m)",       0, step=500, key="p_tela"),
            "entretela": p2.number_input("Entretela ($/m)",  0, step=500, key="p_entretela"),
            "boton":     p3.number_input("Botón ($/un)",     0, step=100, key="p_boton"),
        }
        p4, p5, p6 = st.columns(3)
        prices.update({
            "cierre":   p4.number_input("Cierre ($/un)",   0, step=500, key="p_cierre"),
            "hilo":     p5.number_input("Hilo ($/cono)",   0, step=500, key="p_hilo"),
            "elastico": p6.number_input("Elástico ($/m)",  0, step=100, key="p_elastico"),
        })
        prices["otros"] = st.number_input("Otros (CLP)", 0, step=500, key="p_otros")
        st.session_state.tech_sketch["usa_elastico"] = st.checkbox(
            "El diseño requiere elástico",
            value=bool(st.session_state.tech_sketch.get("usa_elastico", False)),
        )
        profit = st.number_input("Margen de ganancia (%)", 0.0, 300.0, 0.0, step=5.0)
        confirmed = st.checkbox("Confirmo que todos los precios están en CLP")
        if confirmed:
            result = calculate_materials(
                st.session_state.garment_type,
                st.session_state.measurements,
                st.session_state.tech_sketch,
                fw, waste, prices, profit,
            )
            rows = [
                {"Insumo": "Tela",      "Cantidad": f"{result['total_fabric']:.2f} m",    "Subtotal": _fmt(result['cost_fabric'])},
                {"Insumo": "Entretela", "Cantidad": f"{result['interfacing']:.2f} m",     "Subtotal": _fmt(result['cost_interfacing'])},
                {"Insumo": "Botones",   "Cantidad": f"{result['buttons']} un.",            "Subtotal": _fmt(result['cost_buttons'])},
                {"Insumo": "Cierre",    "Cantidad": f"{result['zipper']} un.",             "Subtotal": _fmt(result['cost_zipper'])},
                {"Insumo": "Hilo",      "Cantidad": f"{result['spools']} cono(s)",         "Subtotal": _fmt(result['cost_spools'])},
                {"Insumo": "Elástico",  "Cantidad": f"{result['elastic_m']:.2f} m",       "Subtotal": _fmt(result['cost_elastic'])},
                {"Insumo": "Otros",     "Cantidad": "—",                                   "Subtotal": _fmt(result['cost_other'])},
            ]
            st.table(rows)
            tc1, tc2 = st.columns(2)
            tc1.metric("Costo total por prenda", _fmt(result["total_cost"]))
            if profit:
                tc2.metric("Precio de venta sugerido", _fmt(result["suggested_sale_price"]))
        else:
            st.info("Confirma la moneda CLP para calcular.")

    # Portafolio
    with st.expander("💼 Guardar, publicar y traspasar", expanded=True):
        portfolio = st.session_state.portfolio
        publish = st.checkbox("Publicar este diseño a la venta")
        listing_price, listing_desc, listing_tags = 0, "", ""
        if publish:
            lc1, lc2 = st.columns(2)
            listing_price = lc1.number_input("Precio de venta (CLP)", 1, value=10000, step=500)
            listing_tags = lc2.text_input("Etiquetas (separadas por coma)")
            listing_desc = st.text_area("Descripción del diseño")

        if st.button("Guardar diseño en este dispositivo", type="primary"):
            code = _new_transfer_code(portfolio)
            pdf_path = ""
            if pdf_bytes:
                export_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exportaciones_pdf")
                os.makedirs(export_dir, exist_ok=True)
                pdf_path = os.path.join(export_dir, f"{uuid.uuid4().hex[:10]}.pdf")
                with open(pdf_path, "wb") as f:
                    f.write(pdf_bytes)
            item = {
                "id": f"pat-{uuid.uuid4().hex[:10]}",
                "titulo": st.session_state.design_title.strip() or "Diseño sin título",
                "autor": "Mi Taller", "es_propio": True,
                "en_venta": publish, "precio": listing_price if publish else 0, "moneda": "CLP",
                "etiquetas": [t.strip() for t in listing_tags.split(",") if t.strip()],
                "prenda": st.session_state.garment_type,
                "talla_base": st.session_state.selected_size,
                "medidas": dict(st.session_state.measurements),
                "margen_costura": st.session_state.seam_allowance,
                "bosquejo": dict(st.session_state.tech_sketch),
                "fecha": datetime.now().strftime("%Y-%m-%d"),
                "codigo_traspaso": code,
                "descripcion": listing_desc or f"Molde de {GARMENT_TYPES[st.session_state.garment_type]['nombre']}",
                "miniatura_svg": render_flat_sketch_svg(st.session_state.tech_sketch),
                "pdf_path": pdf_path,
            }
            portfolio.insert(0, item)
            save_portfolio(portfolio)
            st.success(f"✅ Diseño guardado. Código de traspaso: **{code}**")

        # Galería del portafolio
        if portfolio:
            st.markdown("#### Diseños guardados")
            for item in portfolio:
                pc, pd_ = st.columns([1, 3])
                if item.get("miniatura_svg"):
                    pc.markdown(item["miniatura_svg"], unsafe_allow_html=True)
                pd_.markdown(f"**{item.get('titulo','Diseño')}** · {item.get('prenda','').upper()}")
                pd_.caption(f"Talla {item.get('talla_base','')} · {item.get('fecha','')} · Código: `{item.get('codigo_traspaso','—')}`")

        # Importar por código
        st.markdown("#### Importar diseño por código")
        code_inp = st.text_input("Código de traspaso (8 caracteres)", max_chars=8).strip().upper()
        match = next((i for i in portfolio if str(i.get("codigo_traspaso","")).upper() == code_inp), None) if len(code_inp) == 8 else None
        if code_inp and len(code_inp) != 8:
            st.error("El código debe tener exactamente 8 caracteres.")
        if match:
            st.info(f"Vista previa: **{match.get('titulo')}** · {match.get('prenda')} · talla {match.get('talla_base')}")
            if st.button("Importar diseño"):
                imported = dict(match)
                imported["id"] = f"pat-{uuid.uuid4().hex[:10]}"
                imported["codigo_traspaso"] = _new_transfer_code(portfolio)
                portfolio.insert(0, imported)
                save_portfolio(portfolio)
                st.success("Diseño importado.")
        elif code_inp and len(code_inp) == 8:
            st.warning("No se encontró ese código en este portafolio.")


# ---------------------------------------------------------------------------
# Bordado a Máquina — plan de gestión
# ---------------------------------------------------------------------------

def _render_embroidery_plan(result: Dict[str, Any], hoop_label: str) -> None:
    """Muestra el plan de operación completo del bordado para el operador."""
    thread_steps = result["thread_steps"]
    n_colors = len(thread_steps)
    total_stitches = result["stitch_count"]

    machine_speed = 500  # puntadas/min típico en relleno
    stitch_min = total_stitches / machine_speed
    setup_min = max(0, n_colors - 1) * 1.5   # 1.5 min por cambio de hilo
    total_min = stitch_min + setup_min
    total_thread_m = sum(ts["thread_length_mm"] for ts in thread_steps) / 1000

    with st.expander("🗂️ Plan de gestión del bordado", expanded=True):
        # --- Resumen general ---
        st.markdown('<p class="section-title">Resumen</p>', unsafe_allow_html=True)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Tiempo estimado", f"{total_min:.0f} min")
        c2.metric("Cambios de hilo", n_colors - 1)
        c3.metric("Puntadas totales", f"{total_stitches:,}".replace(",", "."))
        c4.metric("Hilo total", f"{total_thread_m:.1f} m")

        # --- Preparación ---
        st.markdown('<p class="section-title" style="margin-top:1.5rem">Preparación de la máquina</p>', unsafe_allow_html=True)
        setup_items = [
            ("1", "Enarca la tela en el bastidor",
             f"Usa el bastidor <strong>{hoop_label}</strong>. La tela debe quedar tensa y completamente plana, sin arrugas."),
            ("2", "Coloca el estabilizador",
             "Fija una entretela cortada (tear-away o cut-away) debajo de la tela para evitar deformaciones durante el bordado."),
            ("3", "Fija el bastidor a la máquina",
             "Encaja el bastidor en el soporte de la bordadora hasta escuchar el clic de ajuste."),
            ("4", "Carga el diseño",
             "Copia el archivo <strong>.pes</strong> al pendrive USB y selecciónalo en la pantalla de la bordadora."),
        ]
        setup_html = ""
        for num, title, detail in setup_items:
            setup_html += (
                f'<div class="op-step">'
                f'<div class="op-num">{num}</div>'
                f'<div class="op-body">'
                f'<p class="op-title">{title}</p>'
                f'<p class="op-action">{detail}</p>'
                f'</div></div>'
            )
        st.markdown(setup_html, unsafe_allow_html=True)

        # --- Secuencia de hilos ---
        st.markdown('<p class="section-title" style="margin-top:1.5rem">Secuencia de hilos</p>', unsafe_allow_html=True)
        steps_html = ""
        for i, ts in enumerate(thread_steps):
            step_min = ts["stitch_count"] / machine_speed
            thread_m = ts["thread_length_mm"] / 1000
            is_first = i == 0
            is_last = i == n_colors - 1

            if is_first:
                action = f"Enhebra el hilo <strong>{ts['color']}</strong> y pulsa <em>Inicio</em> en la máquina."
            elif is_last:
                action = (
                    f"Corta el hilo anterior y enhebra <strong>{ts['color']}</strong>. "
                    "Este es el último color: al terminar, la máquina se detendrá sola."
                )
            else:
                action = f"Corta el hilo anterior. Enhebra <strong>{ts['color']}</strong> y continúa."

            badge = f'<span class="op-badge">Hilo {ts["step"]} de {n_colors}</span>'
            trim_txt = f"✂ {ts['trim_count']} cortes" if ts["trim_count"] > 0 else "sin cortes intermedios"
            steps_html += (
                f'<div class="op-step">'
                f'<div class="thread-swatch" style="background:{ts["color"]};'
                f'width:36px;height:36px;flex-shrink:0;"></div>'
                f'<div class="op-body">'
                f'<p class="op-title">{badge}&nbsp; {ts["color"]}</p>'
                f'<p class="op-action">{action}</p>'
                f'<div class="op-stats">'
                f'<span>⏱ ~{step_min:.1f} min</span>'
                f'<span>🧵 {thread_m:.2f} m de hilo</span>'
                f'<span>📌 {ts["stitch_count"]:,} puntadas</span>'
                f'<span>{trim_txt}</span>'
                f'</div>'
                f'</div></div>'
            )
        # Paso final
        steps_html += (
            '<div class="op-step highlight">'
            '<div class="op-num done">✓</div>'
            '<div class="op-body">'
            '<p class="op-title">Finalizar</p>'
            '<p class="op-action">Retira el bastidor, recorta los hilos sueltos en el reverso y '
            'despega la entretela con cuidado.</p>'
            '</div></div>'
        )
        st.markdown(steps_html, unsafe_allow_html=True)

        # --- Consejos ---
        st.markdown('<p class="section-title" style="margin-top:1.5rem">Consejos de operación</p>', unsafe_allow_html=True)
        tips = [
            "Ajusta la tensión del hilo según el grosor de la tela antes de comenzar (haz una prueba en tela de descarte).",
            "Si la máquina muestra «hilo roto», reduce la velocidad un 20 % o revisa que la bobina esté bien cargada.",
            f"El tiempo de {total_min:.0f} min asume {machine_speed} puntadas/min. Máquinas más lentas o diseños complejos pueden demorar más.",
            "Guarda el archivo .pes junto a una foto del plan de hilos para reutilizarlo sin tener que redigitalizar.",
            f"El bastidor {hoop_label} deja un margen de seguridad de 5 mm en cada lado; no excedas el área útil.",
        ]
        tips_html = "".join(
            f'<li style="font-size:.86rem;color:var(--text);margin-bottom:.45rem;line-height:1.5">{t}</li>'
            for t in tips
        )
        st.markdown(f'<ul style="padding-left:1.3rem;margin:0 0 .5rem">{tips_html}</ul>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Animación de simulación de bordado (HTML5 Canvas)
# ---------------------------------------------------------------------------

def _build_embroidery_animation_html(anim: Dict[str, Any]) -> str:
    pts_json    = json.dumps(anim["pts"])
    colors_json = json.dumps(anim["colors"])
    aspect      = float(anim["aspect"])
    n_colors    = len(anim["colors"])

    MAX_DIM = 480
    if aspect >= 1:
        cw = MAX_DIM
        ch = max(80, round(MAX_DIM / aspect))
    else:
        ch = MAX_DIM
        cw = max(80, round(MAX_DIM * aspect))

    total_pts = len(anim["pts"])
    # Grosor real del hilo (~0,5 mm) relativo al ancho del diseño: así la
    # animación se ve cubierta como el bordado real, sin rayas de fondo.
    thread_frac = float(anim.get("thread_frac", 0.0))

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{overflow-x:hidden}}
body{{
  background:#1e1e2e;
  display:flex;flex-direction:column;align-items:center;
  padding:10px;font-family:system-ui,sans-serif;color:#cdd6f4;
}}
.wrap{{position:relative;border:4px solid #45475a;border-radius:8px;overflow:hidden;
       box-shadow:0 4px 20px rgba(0,0,0,.5);margin-bottom:10px;
       width:100%;max-width:{cw}px}}
/* El lienzo se ajusta al ancho de la columna: nunca corta los extremos */
#sc{{display:block;background:#fafaf8;width:100%;height:auto}}
#nl{{position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none}}
.row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;justify-content:center;margin-top:6px}}
button{{padding:7px 16px;border:none;border-radius:6px;cursor:pointer;font-size:13px;font-weight:600}}
#btnPlay{{background:#89b4fa;color:#1e1e2e}}
#btnPlay:hover{{background:#74c7ec}}
#btnPlay:disabled{{opacity:.45;cursor:default}}
#btnReset{{background:#45475a;color:#cdd6f4}}
#btnReset:hover{{background:#585b70}}
input[type=range]{{width:110px;accent-color:#89b4fa}}
.pill{{display:flex;align-items:center;gap:5px;background:#313244;
       padding:3px 9px;border-radius:999px;font-size:11px}}
.dot{{width:13px;height:13px;border-radius:50%;border:1px solid rgba(255,255,255,.25);flex-shrink:0}}
.pbar-wrap{{width:100%;max-width:{cw}px;margin-top:6px}}
.pbar{{height:7px;background:#313244;border-radius:3px;overflow:hidden}}
.pfill{{height:100%;background:linear-gradient(90deg,#89b4fa,#cba6f7);border-radius:3px;width:0%}}
.stat{{display:flex;justify-content:space-between;font-size:11px;color:#6c7086;margin-top:4px}}
label{{font-size:12px;display:flex;align-items:center;gap:5px}}
</style>
</head>
<body>
<div class="wrap">
  <canvas id="sc" width="{cw}" height="{ch}"></canvas>
  <canvas id="nl" width="{cw}" height="{ch}"></canvas>
</div>
<div class="row">
  <button id="btnPlay">&#9654; Iniciar</button>
  <button id="btnReset">&#8635; Reiniciar</button>
  <label>Velocidad <input type="range" id="spd" min="1" max="100" value="35"></label>
  <div class="pill"><div class="dot" id="cdot"></div><span id="clabel">Hilo 1</span></div>
</div>
<div class="pbar-wrap">
  <div class="pbar"><div class="pfill" id="pf"></div></div>
  <div class="stat"><span id="pcnt">0 puntadas</span><span id="pstep">Hilo 1 de {n_colors}</span></div>
</div>
<script>
const PTS={pts_json};
const COLORS={colors_json};
const TOTAL={total_pts};
const N_COLORS={n_colors};
const CW={cw},CH={ch},PAD=14,THREAD_FRAC={thread_frac};
const DW=CW-PAD*2,DH=CH-PAD*2;

const sc=document.getElementById('sc');
const nl=document.getElementById('nl');
const ctx=sc.getContext('2d');
const nCtx=nl.getContext('2d');

ctx.fillStyle='#fafaf8';
ctx.fillRect(0,0,CW,CH);

let idx=0,colorIdx=0,prevX=null,prevY=null,inJump=true;
let running=false,raf=null,stitchCnt=0;

function toX(n){{return PAD+n/1000*DW;}}
function toY(n){{return PAD+n/1000*DH;}}
function getColor(){{return COLORS[Math.min(colorIdx,COLORS.length-1)];}}

function getBatch(){{
  const v=parseInt(document.getElementById('spd').value);
  return Math.max(1,Math.round(5*Math.pow(2000,(v-1)/99)));
}}

function drawNeedle(x,y){{
  nCtx.clearRect(0,0,CW,CH);
  if(x===null)return;
  nCtx.beginPath();nCtx.arc(x,y,7,0,Math.PI*2);
  nCtx.fillStyle='rgba(0,0,0,.25)';nCtx.fill();
  nCtx.beginPath();nCtx.arc(x,y,4.5,0,Math.PI*2);
  nCtx.fillStyle=getColor();nCtx.fill();
  nCtx.beginPath();nCtx.arc(x,y,1.8,0,Math.PI*2);
  nCtx.fillStyle='#fff';nCtx.fill();
}}

function updateUI(){{
  const pct=TOTAL>0?idx/TOTAL*100:0;
  document.getElementById('pf').style.width=pct.toFixed(2)+'%';
  document.getElementById('pcnt').textContent=stitchCnt.toLocaleString('es-CL')+' puntadas';
  document.getElementById('pstep').textContent='Hilo '+(colorIdx+1)+' de '+N_COLORS;
  document.getElementById('cdot').style.background=getColor();
  document.getElementById('clabel').textContent='Hilo '+(colorIdx+1)+' · '+getColor();
}}

function animate(){{
  if(!running)return;
  const batch=getBatch();
  ctx.lineWidth=Math.max(1.2,THREAD_FRAC*DW);ctx.lineCap='round';ctx.lineJoin='round';
  let pathOpen=false;

  function flushPath(){{if(pathOpen){{ctx.stroke();pathOpen=false;}}}}
  function startPath(x,y){{
    flushPath();
    ctx.beginPath();ctx.strokeStyle=getColor();ctx.moveTo(x,y);pathOpen=true;
  }}

  for(let i=0;i<batch&&idx<TOTAL;i++){{
    const pt=PTS[idx++];
    const nx=pt[0],ny=pt[1],cmd=pt[2];
    const cx=toX(nx),cy=toY(ny);

    if(cmd===0){{           // STITCH
      stitchCnt++;
      if(prevX!==null&&!inJump){{
        if(!pathOpen)startPath(prevX,prevY);
        ctx.lineTo(cx,cy);
      }}else{{
        flushPath();
      }}
      prevX=cx;prevY=cy;inJump=false;
    }}else if(cmd===1){{    // JUMP
      flushPath();prevX=cx;prevY=cy;inJump=true;
    }}else if(cmd===2){{    // COLOR_CHANGE
      flushPath();
      colorIdx=Math.min(colorIdx+1,COLORS.length-1);
      prevX=null;inJump=true;
    }}
  }}
  flushPath();
  drawNeedle(prevX,prevY);
  updateUI();

  if(idx>=TOTAL){{
    running=false;
    drawNeedle(null,null);
    const btn=document.getElementById('btnPlay');
    btn.textContent='✓ Completo';btn.disabled=true;
    updateUI();return;
  }}
  raf=requestAnimationFrame(animate);
}}

function reset(){{
  if(raf)cancelAnimationFrame(raf);
  running=false;idx=0;colorIdx=0;prevX=null;prevY=null;inJump=true;stitchCnt=0;
  ctx.fillStyle='#fafaf8';ctx.fillRect(0,0,CW,CH);
  nCtx.clearRect(0,0,CW,CH);
  const btn=document.getElementById('btnPlay');
  btn.textContent='&#9654; Iniciar';btn.disabled=false;
  updateUI();
  document.getElementById('pf').style.width='0%';
}}

document.getElementById('btnPlay').addEventListener('click',()=>{{
  if(!running&&idx<TOTAL){{
    running=true;
    document.getElementById('btnPlay').textContent='&#9646;&#9646; Pausar';
    animate();
  }}else if(running){{
    running=false;if(raf)cancelAnimationFrame(raf);
    document.getElementById('btnPlay').textContent='&#9654; Continuar';
  }}
}});
document.getElementById('btnReset').addEventListener('click',reset);
updateUI();
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Bordado a Máquina
# ---------------------------------------------------------------------------

def _embroidery_step() -> None:
    st.markdown("## 🧵 Bordado a Máquina · Brother PES")
    st.info(
        "Convierte tu imagen en un diseño editable: elige la puntada, el color y el tamaño de "
        "cada zona, agrega nombres o frases y genera el archivo PES para tu bordadora Brother.",
        icon="ℹ️",
    )

    wf_steps = [
        ("1", "Subir imagen", "PNG/JPG con formas definidas, o empieza solo con textos"),
        ("2", "Crear diseño", "Se separa en zonas por color: rellenos y trazos"),
        ("3", "Editar", "Puntada, densidad, ángulo, color, tamaño, posición y orden"),
        ("4", "Generar PES", "Puntadas reales, animación y plan de hilos"),
        ("5", "Exportar", "Descarga el .pes y cópialo al pendrive de tu bordadora"),
    ]
    cards_html = "".join(
        f'<div class="emb-wf-card"><div class="emb-wf-num">{num}</div>'
        f'<div class="emb-wf-title">{title}</div><div class="emb-wf-desc">{desc}</div></div>'
        for num, title, desc in wf_steps
    )
    st.markdown(
        f'<p class="section-title">Flujo de trabajo</p><div class="emb-wf-wrap">{cards_html}</div>',
        unsafe_allow_html=True,
    )

    hoop_options = {
        "100 × 100 mm": (100.0, 100.0),
        "130 × 180 mm": (130.0, 180.0),
        "180 × 130 mm": (180.0, 130.0),
        "200 × 200 mm": (200.0, 200.0),
    }
    ss = st.session_state
    ss.setdefault("emb_design", None)
    ss.setdefault("emb_version", 0)
    ss.setdefault("emb_seq", 0)
    ss.setdefault("emb_history", [])
    ss.setdefault("emb_selected", None)
    ss.setdefault("emb_select_last", False)

    uploaded = st.file_uploader(
        "Sube un diseño PNG, JPG o WEBP",
        type=["png", "jpg", "jpeg", "webp", "bmp"],
        key="emb_upload",
        help="Mejores resultados con dibujos limpios, formas grandes y fondo uniforme.",
    )

    with st.container(border=True):
        st.markdown("#### Configuración")
        col_a, col_b = st.columns(2, gap="medium")
        with col_a:
            hoop_label = st.selectbox("Bastidor Brother", list(hoop_options), index=1, key="hoop_sel")
            hoop_w, hoop_h = hoop_options[hoop_label]
            design_w = st.slider(
                "Ancho inicial del diseño (mm)", 10, int(hoop_w - 10),
                min(80, int(hoop_w - 10)), step=5, key="design_w_sl",
                help="Después puedes agrandar o achicar cada objeto en el editor.",
            )
            max_colors = st.slider("Máximo de colores", 1, 12, 8, key="max_col_sl")
        with col_b:
            pes_ver = st.selectbox(
                "Versión PES", [6, 1],
                format_func=lambda v: "PES 6 · RGB" if v == 6 else "PES 1 · Paleta Brother",
                key="pes_ver_sel",
            )
            remove_bg = st.checkbox("Eliminar fondo blanco / muy claro", value=True, key="rem_bg_cb")

        c1, c2 = st.columns(2)
        if c1.button("✨ Crear diseño editable desde la imagen", type="primary",
                     use_container_width=True, disabled=uploaded is None, key="emb_create"):
            try:
                with st.spinner("Separando colores y zonas…"):
                    design = design_from_image(
                        uploaded.getvalue(), hoop_w, hoop_h, float(design_w), max_colors, remove_bg,
                    )
            except ValueError as exc:
                st.error(str(exc))
            else:
                ss.emb_design, ss.emb_history = design, []
                ss.emb_version += 1
                ss.emb_selected, ss["pes_result"] = None, None
                st.rerun()
        if c2.button("🔤 Empezar solo con textos / nombres", use_container_width=True, key="emb_blank"):
            ss.emb_design, ss.emb_history = new_design(hoop_w, hoop_h), []
            ss.emb_version += 1
            ss.emb_selected, ss["pes_result"] = None, None
            st.rerun()

    design = ss.emb_design
    if design is None:
        st.caption("Crea el diseño desde una imagen o empieza con textos para abrir el editor.")
        return
    if (design["hoop"]["w"], design["hoop"]["h"]) != (hoop_w, hoop_h):
        design = dict(design, hoop={"w": hoop_w, "h": hoop_h})
        ss.emb_design = design

    # --- Editor ---
    st.markdown("#### ✏️ Editor de bordado")
    change = editor_bordado(
        editor_payload(design), ss.emb_version, ss.emb_seq,
        selected=ss.emb_selected, select_last=ss.emb_select_last,
        key=f"emb_editor_{ss.emb_version}",
    )
    ss.emb_select_last = False
    if change and change.get("version") == ss.emb_version and change.get("seq", 0) > ss.emb_seq:
        try:
            updated = apply_editor_changes(design, change)
        except ValueError as exc:
            ss.emb_seq = change["seq"]
            st.error(str(exc))
        else:
            ss.emb_history = (ss.emb_history + [design])[-30:]
            ss.emb_design = updated
            ss.emb_seq = change["seq"]
            ss.emb_selected = change.get("selected")
            action = (change.get("action") or {}).get("type")
            ss.emb_select_last = action in ("add_text", "duplicate")
            ss["pes_result"] = None
            st.rerun()

    for warning in design_warnings(design):
        st.warning(warning, icon="⚠️")

    b1, b2, b3 = st.columns([1, 2, 1])
    if b1.button("↶ Deshacer", use_container_width=True, disabled=not ss.emb_history, key="emb_undo"):
        ss.emb_design = ss.emb_history.pop()
        ss.emb_version += 1
        ss["pes_result"] = None
        st.rerun()
    if b2.button("🧵 Generar PES con lo editado", type="primary", use_container_width=True, key="emb_btn"):
        try:
            with st.spinner("Generando puntadas por objeto…"):
                ss["pes_result"] = build_pes_from_design(design, pes_ver)
        except ValueError as exc:
            ss["pes_result"] = None
            st.error(str(exc))
    if b3.button("Empezar de nuevo", use_container_width=True, key="emb_reset"):
        ss.emb_design, ss.emb_history, ss["pes_result"] = None, [], None
        st.rerun()

    result = ss.get("pes_result")
    if result is None:
        st.caption("Cuando termines de editar, presiona «Generar PES» para ver las puntadas reales y descargar.")
        return

    # Resultados
    col_prev, col_info = st.columns([2, 3], gap="large")

    with col_prev:
        if result.get("stitch_preview_png"):
            tab_col, tab_st = st.tabs(["🎨 Colores", "🧵 Bordado animado"])
            with tab_col:
                st.image(result["preview_png"], caption="Colores simplificados del diseño", use_container_width=True)
            with tab_st:
                anim = result.get("animation_data")
                if anim and anim.get("pts"):
                    html_anim = _build_embroidery_animation_html(anim)
                    components.html(html_anim, height=640, scrolling=True)
                else:
                    st.image(result["stitch_preview_png"], caption="Simulación de puntadas reales", use_container_width=True)
                    st.caption("Cada línea es una puntada individual, igual a como las bordará la máquina.")
        else:
            st.image(result["preview_png"], caption="Vista de colores simplificada", use_container_width=True)

    with col_info:
        m1, m2, m3 = st.columns(3)
        m1.metric("Puntadas", f"{result['stitch_count']:,}".replace(",", "."))
        m2.metric("Tamaño", f"{result['width_mm']:.0f}×{result['height_mm']:.0f} mm")
        m3.metric("Colores", len(result["colors"]))
        st.caption(
            f"Pipeline: {result['stitch_type']}  ·  "
            f"Densidad típica: {result['row_spacing_mm']:g} mm  ·  PES {result['pes_version']}"
        )

        # Paleta de colores
        swatches = "".join(
            f'<span style="display:inline-block;width:22px;height:22px;border-radius:50%;'
            f'background:{c};border:2px solid rgba(0,0,0,.12);margin:2px;" title="{c}"></span>'
            for c in result["colors"]
        )
        st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:2px;margin:.5rem 0">{swatches}</div>', unsafe_allow_html=True)

        # Timeline de hilos
        st.markdown("**Secuencia de hilos**")
        timeline_html = '<div class="thread-timeline">'
        for ts in result["thread_steps"]:
            timeline_html += f"""
            <div class="thread-row">
              <div class="thread-swatch" style="background:{ts['color']}"></div>
              <span class="thread-step-num">Etapa {ts['step']}</span>
              <span class="thread-hex">{ts['color']}</span>
              <span class="thread-stat">{ts['stitch_count']:,} pts</span>
              <span class="thread-stat">{ts['thread_length_mm']/10:.1f} cm</span>
              <span class="thread-stat">{ts['trim_count']} cortes</span>
            </div>"""
        timeline_html += '</div>'
        st.markdown(timeline_html, unsafe_allow_html=True)

    # Descarga
    base_name = os.path.splitext(uploaded.name)[0] if uploaded is not None else "bordado_textos"
    fname = re.sub(r"[^A-Za-z0-9_-]+", "_", base_name).strip("_") or "bordado_loreto"
    st.download_button(
        "⬇ Descargar archivo Brother PES",
        data=result["file_bytes"],
        file_name=f"{fname}.pes",
        mime="application/octet-stream",
        type="primary",
        use_container_width=True,
        key="emb_dl",
    )
    st.caption(
        "Para reducir puntadas: en el editor baja la densidad (más mm entre filas) o usa menos colores. "
        "Prueba siempre en tela de descarte antes de bordar la prenda definitiva."
    )
    st.warning(
        "Confirma que tu modelo Brother acepte PES antes de usar el archivo en la máquina.",
        icon="⚠️",
    )

    # --- Plan de gestión del bordado ---
    _render_embroidery_plan(result, hoop_label)


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------

def main() -> None:
    st.set_page_config(
        page_title="Costuras Loreto · Moldería y Bordado",
        page_icon="✂️",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    _init_state()

    # Toggle tema en la barra superior de Streamlit
    dark = st.toggle("Tema oscuro", value=st.session_state.dark_theme, key="theme_toggle")
    st.session_state.dark_theme = dark

    _inject_css(dark)
    _render_header()

    tab_m, tab_b = st.tabs(["✂  Moldería 1:1", "🧵  Bordado de Máquina"])

    with tab_m:
        page = st.session_state.wizard_page
        st.markdown(_build_stepper_html(page), unsafe_allow_html=True)

        if page == 0:
            _idea_step()
        elif page == 1:
            _sketch_step()
        elif page == 2:
            _measurements_step()
        elif page == 3:
            _pattern_step()
        else:
            _result_step()

        _render_nav(page)

    with tab_b:
        _embroidery_step()


if __name__ == "__main__":
    main()
