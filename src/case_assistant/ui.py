"""Helpers shared by the pages."""
from __future__ import annotations

import re

import streamlit as st

from case_assistant.config import DATABASE, FALLBACK, PROVIDER
from case_assistant.data import load_cases
from case_assistant.llm import get_model
from case_assistant.schemas import Statement
from case_assistant.service import Service
from case_assistant.store import Store
from case_assistant.telemetry import start


@st.cache_data
def _cases():
    return load_cases()


@st.cache_resource
def _tracing() -> bool:
    return start()


@st.cache_resource
def _model(provider: str):
    return get_model(provider)


def service() -> Service:
    """A new database connection for each run, so two people never share a transaction."""
    _tracing()
    return Service(_cases(), Store(DATABASE), _model(PROVIDER), fallback=_model(FALLBACK) if FALLBACK else None)


def plain(text: str) -> str:
    """Show the text of a model as text: no links, images or formatting."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$<>~:])", r"\\\1", text)


def show(statements: list[Statement]) -> None:
    st.markdown("\n".join(f"- {plain(s.text)} " + " ".join(f":blue-badge[{plain(i)}]" for i in s.evidence) for s in statements))
