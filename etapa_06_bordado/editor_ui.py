"""Componente Streamlit del editor de bordado (HTML/JS en editor_component/)."""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

import streamlit.components.v1 as components

_COMPONENT = components.declare_component(
    "editor_bordado",
    path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "editor_component"),
)


def editor_bordado(
    payload: Dict[str, Any],
    version: int,
    seq: int,
    selected: Optional[str] = None,
    select_last: bool = False,
    key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Muestra el editor y devuelve el último cambio hecho por el usuario."""
    return _COMPONENT(
        payload=payload, version=version, seq=seq, selected=selected,
        select_last=select_last, key=key, default=None,
    )
