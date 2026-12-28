"""Helpers shared by the pages."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import streamlit as st

from case_assistant.auth import Accounts, Forbidden, User, require
from case_assistant.config import DATABASE, FALLBACK, PROVIDER
from case_assistant.data import load_cases
from case_assistant.llm import get_model
from case_assistant.schemas import Statement
from case_assistant.service import Service
from case_assistant.store import Store
from case_assistant.telemetry import start

SESSION = timedelta(hours=8)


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


def accounts() -> Accounts:
    return Accounts(Store(DATABASE))


def sign_in(user: User) -> None:
    """The session is kept on the server. Everything from an earlier person in this browser tab is forgotten."""
    st.session_state.clear()
    st.session_state.account = (user.name, user.session, datetime.now(UTC) + SESSION)
    st.rerun()


def user() -> User | None:
    """Read again for each run, so a closed account or another role counts at the next click."""
    name, session, until = st.session_state.get("account", ("", 0, datetime.now(UTC)))
    return accounts().current(name, session) if datetime.now(UTC) < until else None


def allowed(step: str) -> User:
    person = user()
    try:
        if person is None:
            raise Forbidden("Sign in again")
        require(person, step)
    except Forbidden as error:
        st.error(str(error))
        st.stop()
    return person


def plain(text: str) -> str:
    """Show the text of a model as text: no links, images or formatting."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$<>~:])", r"\\\1", text)


def show(statements: list[Statement]) -> None:
    st.markdown("\n".join(f"- {plain(s.text)} " + " ".join(f":blue-badge[{plain(i)}]" for i in s.evidence) for s in statements))
