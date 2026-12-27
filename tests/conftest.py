import pytest

from case_assistant.data import load_cases
from case_assistant.llm import OfflineModel
from case_assistant.service import Service
from case_assistant.store import Store


@pytest.fixture(scope="session")
def cases():
    return load_cases()


@pytest.fixture
def service(cases):
    return Service(cases, Store(":memory:"), OfflineModel())
