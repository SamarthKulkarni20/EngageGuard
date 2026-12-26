import streamlit as st
import engageguard_ready as ui
from engageguard_ready.history import show
from EngageGuard_Host.access import require_instructor

st.set_page_config(page_title="EngageGuard | Saved sessions",layout="wide")
ui.apply()
require_instructor()
with st.sidebar:
    ui.navigation()
ui.title("Saved sessions","Review saved results and export reports. Start times are local.")
show()
