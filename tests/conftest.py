import pytest

from case_assistant import auth
from case_assistant.data import load_cases
from case_assistant.llm import OfflineModel
from case_assistant.service import Service
from case_assistant.store import Store


@pytest.fixture(autouse=True)
def quick_passwords(monkeypatch):
    """The real setting needs 32 MB and a moment for each password."""
    monkeypatch.setattr(auth, "SCRYPT", {"n": 16, "r": 1, "p": 1})


@pytest.fixture(scope="session")
def cases():
    return load_cases()


@pytest.fixture
def service(cases):
    return Service(cases, Store(":memory:"), OfflineModel())
