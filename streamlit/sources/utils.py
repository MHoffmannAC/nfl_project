from pathlib import Path
from typing import Any

import dill
import pandas as pd

import streamlit as st


def _disable_keras_clear_session() -> None:
    """Stop Streamlit from resetting Keras' global state between reruns.

    Streamlit calls keras.backend.clear_session() after every script run of
    every session. In Keras 3 that replaces the global state of all threads,
    so a model being unpickled (or predicting) in another session's thread
    loses its name-scope stack and crashes with "pop from empty list". The
    models here are cached and never rebuilt, so there is nothing to clear.
    """
    import keras  # noqa: PLC0415 # only pay the TensorFlow import when a model loads

    keras.backend.clear_session = lambda *_args, **_kwargs: None


@st.cache_resource(show_spinner=False)
def load_dill_model(path: str) -> Any:  # noqa: ANN401
    """Load a pickled model once per process and share it across sessions."""
    _disable_keras_clear_session()
    with Path(path).open("rb") as f:
        return dill.load(f)  # noqa: S301 # trusted model files from this repo


def ensure_user_timezone() -> None:
    """Store the browser's timezone in st.session_state["user_timezone"].

    The client_timezone component only returns the real value after one rerun,
    so it is read once more on the run after the first one.
    """
    from client_timezone import client_timezone  # noqa: PLC0415 # only pages with times

    if "user_timezone" not in st.session_state:
        st.session_state["user_timezone"] = client_timezone()
        st.session_state["user_timezone_rerun"] = True
    elif st.session_state.get("user_timezone_rerun", False):
        st.session_state["user_timezone"] = client_timezone()
        st.session_state["user_timezone_rerun"] = False


def is_logged_in() -> bool:
    """True when the user is logged in through `login.py` (streamlit_authenticator)."""
    return bool(st.session_state.get("authentication_status"))


def display_table(
    display_df: pd.DataFrame,
    highlight: int,
    highlight2: int | None = None,
    column_widths: list[int] | None = None,
) -> None:
    def _highlight_rows(row: pd.Series, num_rows: int, num_rows2: int) -> list[str]:
        return [
            "background-color: white; color: #00093a"
            if row.name < num_rows
            else "background-color: #00239c; color: white"
            if num_rows2 is not None and row.name < num_rows2
            else ""
            for _ in row
        ]

    styles = [
        {
            "selector": "table",
            "props": [("border-collapse", "collapse"), ("width", "400px")],
        },
        {
            "selector": "th, td",
            "props": [
                ("border", "1px solid #ddd"),
                ("padding", "8px"),
                ("text-align", "center"),
            ],
        },
        {
            "selector": "th",
            "props": [("background-color", "#800020"), ("color", "white")],
        },
    ]

    if column_widths is not None:
        styles += [
            {"selector": f".col{i}", "props": [("width", f"{width}px")]}
            for i, width in enumerate(column_widths)
        ]

    html = (
        display_df.reset_index()
        .style.set_table_styles(styles)
        .apply(_highlight_rows, axis=1, args=(highlight, highlight2))
        .hide(axis="index")
        .to_html()
    )

    # Center the table in a div
    st.markdown(
        f"""
        <div style="display:flex; justify-content:left;">
            <div style="width:600px;">
                {html}
        """,
        unsafe_allow_html=True,
    )
