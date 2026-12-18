from hashlib import sha256
import os
from pathlib import Path
import re

import streamlit as st
import streamlit.components.v1 as components


browser_workspace = components.declare_component(
    "browser_workspace", path=str(Path(__file__).with_name("workspace_component")),
)


def initialize_workspace():
    result = browser_workspace(key="browser_workspace")
    if not isinstance(result, dict):
        st.stop()
    token = result.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
        st.error("Allow site storage in your browser, then reload Document Bridge to open your workspace.")
        st.stop()
    if st.session_state.get("workspace_token", token) != token:
        st.error("Your browser workspace changed. Reload Document Bridge to open the new workspace.")
        st.stop()
    st.session_state.workspace_token = token


def workspace_token():
    token = st.session_state.get("workspace_token") or os.getenv("DOCUMENT_BRIDGE_WORKSPACE_TOKEN", "")
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise RuntimeError("A browser workspace must be opened before accessing saved data.")
    return token


def workspace_owner():
    return sha256(workspace_token().encode("ascii")).hexdigest()
