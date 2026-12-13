"""Presentation only. No data, permissions, model or session-state changes."""
from pathlib import Path


def apply_refined_ui():
    import streamlit as st
    css = Path(__file__).with_name("refined.css").read_text(encoding="utf-8")
    st.markdown("<style>" + css + "</style>", unsafe_allow_html=True)
