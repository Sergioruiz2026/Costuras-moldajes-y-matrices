"""
Etapa 04: Calculadora automática de materiales e insumos de confección.
"""
from typing import Dict, Any
from etapa_01_nucleo.constantes import (
    GARMENT_TYPES,
    build_component_measurements,
    build_component_sketch,
    default_length_cm,
)


def calculate_materials(
    garment_type: str,
    measurements: Dict[str, float],
    tech_sketch: Dict[str, Any],
    fabric_width: int,
    shrinkage_pct: int,
    prices: Dict[str, float],
    profit_margin_pct: float = 0.0,
) -> Dict[str, Any]:
    """Calcula metros de tela, entretela, botones, cierres, hilos y presupuesto."""
    if garment_type in ("terno", "conjunto"):
        defaults = (
            ["chaqueta", "pantalon"]
            if garment_type == "terno"
            else ["blusa_envolvente", "pantalon_palazzo"]
        )
        allowed = set(GARMENT_TYPES) - {"terno", "conjunto"}
        components = [
            component
            for component in tech_sketch.get("componentes", defaults)
            if component in allowed
        ] or defaults
        component_results = []
        component_prices = dict(prices)
        component_prices["otros"] = 0
        for component in components:
            component_sketch = build_component_sketch(tech_sketch, component)
            component_results.append(
                calculate_materials(
                    component,
                    build_component_measurements(measurements, tech_sketch, component),
                    component_sketch,
                    fabric_width,
                    shrinkage_pct,
                    component_prices,
                )
            )
        totals = {
            key: sum(result[key] for result in component_results)
            for key in (
                "interfacing", "buttons", "zipper", "spools", "cost_fabric",
                "cost_interfacing", "cost_buttons", "cost_zipper", "cost_spools",
                "elastic_m", "cost_elastic",
            )
        }
        total_fabric = round(sum(result["total_fabric"] for result in component_results), 2)
        cost_other = prices.get("otros", 0)
        total_cost = sum(
            totals[key]
            for key in (
                "cost_fabric", "cost_interfacing", "cost_buttons",
                "cost_zipper", "cost_spools", "cost_elastic",
            )
        ) + cost_other
        zipper_desc = " · ".join(
            f"{component}: {result['zipper_desc']}"
            for component, result in zip(components, component_results)
            if result["zipper"]
        ) or "No requiere"
        return {
            **totals,
            "total_fabric": total_fabric,
            "zipper_desc": zipper_desc,
            "cost_other": cost_other,
            "total_cost": total_cost,
            "cost_per_garment": total_cost,
            "suggested_sale_price": total_cost * (1 + profit_margin_pct / 100.0),
            "componentes": components,
        }

    len_m = measurements["largo_prenda"] / 100.0
    sleeve_m = 0.0 if tech_sketch.get("manga") == "sin_mangas" else measurements["largo_manga"] / 100.0
    width_factor = 1.12 if fabric_width == 140 else 1.0
    waste_factor = 1.0 + (shrinkage_pct / 100.0)
    sil_extra = 0.25 if tech_sketch.get("silueta") in ("evase", "oversize") else 0.0
    pleat_extra = 0.30 if tech_sketch.get("tiene_pliegues") else 0.0

    base_fabric = 1.4
    interfacing = 0.3
    buttons = 6 if tech_sketch.get("tiene_botones") else 0
    zipper = 1 if tech_sketch.get("tiene_cierre") else 0
    zipper_desc = "1 cierre invisible 45 cm" if zipper else "No requiere"
    spools = 1

    if garment_type in ("camisa", "polera", "chaleco", "blusa_envolvente"):
        base_fabric = (len_m + sleeve_m + 0.35 + sil_extra) * width_factor
        interfacing = 0.45
        buttons = max(6, round(measurements["largo_prenda"] / 8.5)) if tech_sketch.get("tiene_botones") else 0
        if garment_type == "blusa_envolvente":
            base_fabric = (len_m * 1.35 + 0.45 + sil_extra) * width_factor
            interfacing, buttons = 0.25, 0
    elif garment_type == "vestido":
        base_fabric = (len_m * 1.85 + sleeve_m * 0.6 + 0.35 + sil_extra + pleat_extra) * width_factor
        largo_cat = tech_sketch.get("largo_categoria", "cadera")
        if tech_sketch.get("largo_vestido_cm") or largo_cat in ("midi", "largo"):
            # Vestido midi/largo: la tela depende del largo real del vestido
            dress_m = float(tech_sketch.get("largo_vestido_cm") or
                            default_length_cm(measurements, "vestido", largo_cat)) / 100.0
            base_fabric = max(base_fabric, (dress_m * 1.25 + sleeve_m * 0.6 + 0.25
                                            + sil_extra * 2 + pleat_extra) * width_factor)
        interfacing = 0.35
        buttons = 5 if tech_sketch.get("tiene_botones") else 1
        zipper, zipper_desc, spools = 1, "1 cierre invisible 50 cm", 2
    elif garment_type in ("pantalon", "short"):
        base_fabric = (len_m * 1.35 + 0.45 + sil_extra) * width_factor
        interfacing, buttons, zipper, zipper_desc, spools = 0.25, 2, 1, "1 cierre metálico 18 cm", 2
    elif garment_type == "pantalon_palazzo":
        leg_m = measurements.get(
            "largo_exterior_pantalon",
            measurements.get("entrepierna", 78.0) + 25.0,
        ) / 100.0
        base_fabric = (leg_m * 1.7 + 0.55 + sil_extra) * width_factor
        interfacing, buttons, zipper, zipper_desc, spools = 0.3, 1, 1, "1 cierre pantalón", 2
    elif garment_type == "falda":
        base_fabric = (len_m * 1.4 + 0.3 + sil_extra + pleat_extra) * width_factor
        largo_cat = tech_sketch.get("largo_categoria", "cadera")
        if tech_sketch.get("largo_falda_cm") or largo_cat in ("midi", "largo"):
            skirt_m = float(tech_sketch.get("largo_falda_cm") or
                            default_length_cm(measurements, "falda", largo_cat)) / 100.0
            base_fabric = max(base_fabric, (skirt_m * 1.3 + 0.3 + sil_extra * 2 + pleat_extra) * width_factor)
        interfacing = 0.25
        buttons = 4 if tech_sketch.get("tiene_botones") else 1
        zipper, zipper_desc = 1, "1 cierre invisible 20 cm"
    elif garment_type == "chaqueta":
        base_fabric = (len_m * 1.65 + sleeve_m + 0.45 + sil_extra) * width_factor
        interfacing, spools = 0.95, 2
        buttons = 4 if tech_sketch.get("tiene_botones") else 1
    elif garment_type == "delantal":
        base_fabric = max(0.9, len_m + 0.55)
        interfacing, buttons, zipper, zipper_desc, spools = 0.0, 0, 0, "No requiere", 1
    elif garment_type == "bolso":
        base_fabric = 0.9
        interfacing, buttons, zipper, zipper_desc, spools = 0.45, 0, 1, "1 cierre", 1

    total_fabric = round(base_fabric * waste_factor, 2)
    elastic_m = 0.0
    if garment_type in ("pantalon", "pantalon_palazzo", "short") and tech_sketch.get("usa_elastico"):
        elastic_m = round(measurements["cintura"] / 100.0, 2)
    cost_fabric = total_fabric * prices.get("tela", 0)
    cost_interfacing = interfacing * prices.get("entretela", 0)
    cost_buttons = buttons * prices.get("boton", 0)
    cost_zipper = zipper * prices.get("cierre", 0)
    cost_spools = spools * prices.get("hilo", 0)
    cost_elastic = elastic_m * prices.get("elastico", 0)
    cost_other = prices.get("otros", 0)
    total_cost = (
        cost_fabric + cost_interfacing + cost_buttons + cost_zipper
        + cost_spools + cost_elastic + cost_other
    )

    return {
        "total_fabric": total_fabric,
        "interfacing": interfacing,
        "buttons": buttons,
        "zipper": zipper,
        "zipper_desc": zipper_desc,
        "spools": spools,
        "cost_fabric": cost_fabric,
        "cost_interfacing": cost_interfacing,
        "cost_buttons": cost_buttons,
        "cost_zipper": cost_zipper,
        "cost_spools": cost_spools,
        "elastic_m": elastic_m,
        "cost_elastic": cost_elastic,
        "cost_other": cost_other,
        "total_cost": total_cost,
        "cost_per_garment": total_cost,
        "suggested_sale_price": total_cost * (1 + profit_margin_pct / 100.0),
    }
