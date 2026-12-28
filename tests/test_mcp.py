import asyncio
import json
import os
import sys

import pytest
from mcp import Client, StdioServerParameters

from case_assistant import config
from case_assistant.mcp_server import server
from case_assistant.store import Store

CASE = "CUS-000664"


def talk(target, *calls):
    async def run():
        async with Client(target) as client:
            tools = (await client.list_tools()).tools
            return tools, [json.loads((await client.call_tool(name, arguments)).content[0].text) for name, arguments in calls]
    return asyncio.run(run())


def test_tools_are_read_only_and_audited(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "cases.db")
    tools, (cases, evidence, found, wrong, missing) = talk(
        server, ("list_cases", {"limit": 2}), ("case_evidence", {"customer_id": CASE}),
        ("search_payments", {"customer_id": CASE, "country": "Country C"}),
        ("search_payments", {"customer_id": CASE, "direction": "SIDEWAYS"}), ("linked_customers", {"customer_id": "CUS-0"}))
    assert len(tools) == 6 and all(t.annotations.read_only_hint for t in tools)
    assert cases[0]["customer_id"] == CASE and evidence[0]["id"] == "E1"
    assert "£315.85" in found["fact"] and "direction" in wrong["error"] and missing["error"] == "no such case"
    assert len(Store(config.DATABASE).rows("SELECT * FROM audit WHERE event = 'mcp_search'")) == 3


def test_the_law_is_searched_and_recorded(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE", tmp_path / "cases.db")
    _, (found,) = talk(server, ("search_regulations", {"query": "What does regulation 40(3) say?"}))
    assert found[0]["regulation"] == "40(3)" and "five years" in found[0]["text"]
    assert "40(3)" in Store(config.DATABASE).rows("SELECT detail FROM audit")[0]["detail"]


def test_it_starts_as_a_program(tmp_path):
    parameters = StdioServerParameters(command=sys.executable, args=["-m", "case_assistant.mcp_server"],
                                       env={**os.environ, "CASE_DATABASE": str(tmp_path / "cases.db")})
    tools, (cases,) = talk(parameters, ("list_cases", {}))
    assert len(cases) == 20 and {t.name for t in tools} >= {"search_payments", "case_evidence"}


@pytest.mark.parametrize("name", ["approve", "decide", "prepare", "letter"])
def test_no_tool_changes_a_case(name):
    tools, _ = talk(server)
    assert not [t.name for t in tools if name in t.name]
