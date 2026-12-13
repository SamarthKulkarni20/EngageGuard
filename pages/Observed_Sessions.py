import streamlit as st
import engageguard_ready as ui
from engageguard_ready.history import show
from EngageGuard_Host.access import require_instructor

st.set_page_config(page_title="EngageGuard | Observed sessions",layout="wide")
ui.apply()
require_instructor()
with st.sidebar:
    ui.navigation()
ui.title("Observed sessions","Browse retained meetings and local observations.")
show()
