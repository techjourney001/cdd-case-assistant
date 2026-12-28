"""MCP server: lets an AI application that supports the Model Context Protocol read the cases. It cannot change anything.

    python -m case_assistant.mcp_server

It runs on this computer over standard input and output, and records each search in the audit log. Names are not returned.
"""
from __future__ import annotations

import json
from functools import lru_cache

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from case_assistant import config
from case_assistant.data import load_cases
from case_assistant.knowledge import load_knowledge
from case_assistant.policy import minimum_action
from case_assistant.store import Store
from case_assistant.telemetry import start
from case_assistant.tools import LinkedCustomers, PaymentTotals, SearchPayments, Toolbox, law_text

server = MCPServer("cdd-case-assistant", instructions="Simulated customer due diligence cases. Cite the evidence ids. "
                   "Describe what the records show and leave conclusions about the customer to a person.")
cases = lru_cache(1)(load_cases)
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def run(customer_id: str, name: str, arguments: dict) -> str:
    if customer_id not in cases():
        return json.dumps({"error": "no such case"})
    tools = Toolbox(cases()[customer_id], cases())
    result = tools.call(name, arguments)
    record(customer_id, tools.calls[0])
    return result


def record(customer_id: str, call: dict) -> None:
    store = Store(config.DATABASE)
    with store.transaction():
        store.audit("MCP client", "mcp_search", customer_id, **call)


@server.tool(annotations=READ_ONLY)
def list_cases(limit: int = 20) -> str:
    """List the cases with the highest priority: customer number, score and the lowest action allowed."""
    order = sorted(cases().values(), key=lambda c: (-c.score, c.customer_id))[:max(1, min(limit, 100))]
    return json.dumps([{"customer_id": c.customer_id, "score": c.score, "minimum_action": minimum_action(c)} for c in order])


@server.tool(annotations=READ_ONLY)
def case_evidence(customer_id: str) -> str:
    """Read the numbered facts of one case."""
    if customer_id not in cases():
        return json.dumps({"error": "no such case"})
    record(customer_id, {"tool": "case_evidence"})
    return json.dumps([{"id": e.id, "source": e.source, "fact": e.text} for e in
                       Toolbox(cases()[customer_id], cases()).evidence], ensure_ascii=False)


@server.tool(annotations=READ_ONLY, description=SearchPayments.__doc__)
def search_payments(customer_id: str, direction: str | None = None, country: str | None = None, min_amount: float | None = None,
                    max_amount: float | None = None, from_date: str | None = None, to_date: str | None = None) -> str:
    return run(customer_id, "search_payments", {"direction": direction, "country": country, "min_amount": min_amount,
                                                "max_amount": max_amount, "from_date": from_date, "to_date": to_date})


@server.tool(annotations=READ_ONLY, description=PaymentTotals.__doc__)
def payment_totals(customer_id: str, group_by: str = "month", direction: str | None = None) -> str:
    return run(customer_id, "payment_totals", {"group_by": group_by, "direction": direction})


@server.tool(annotations=READ_ONLY, description=LinkedCustomers.__doc__)
def linked_customers(customer_id: str) -> str:
    return run(customer_id, "linked_customers", {})


@server.tool(annotations=READ_ONLY)
def search_regulations(query: str) -> str:
    """Search the UK Money Laundering Regulations 2017. Gives the paragraphs that fit best, which may not hold the answer."""
    found = load_knowledge().search(query[:300])
    record("", {"tool": "search_regulations", "arguments": {"query": query[:300]}, "found": [p.id for p in found]})
    return json.dumps([{"regulation": p.paragraph, "text": law_text(p), "url": p.url} for p in found], ensure_ascii=False)


if __name__ == "__main__":
    start()
    server.run()
