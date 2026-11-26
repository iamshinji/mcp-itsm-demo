"""End-to-end tests: a real MCP client talks to the server in-process."""

import json
import logging
from datetime import datetime

import pytest
from mcp import Client

from itsm_demo.server import mcp as server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def call(tool: str, arguments: dict | None = None):
    async with Client(server) as client:
        return await client.call_tool(tool, arguments or {})


async def test_exposes_exactly_three_read_only_tools():
    async with Client(server) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    assert set(tools) == {"search_tickets", "incident_timeline", "recent_changes"}
    for tool in tools.values():
        assert tool.description, f"{tool.name} needs a description"
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.annotations.open_world_hint is False


async def test_search_finds_similar_past_incidents():
    result = await call("search_tickets", {"query": "payment timeout", "ticket_type": "incident"})

    assert not result.is_error
    numbers = [t["number"] for t in result.structured_content["tickets"]]
    assert set(numbers[:2]) == {"INC0001001", "INC0001003"}
    assert all(n.startswith("INC") for n in numbers)


async def test_search_filters_by_application():
    result = await call("search_tickets", {"query": "batch", "application": "APP-LEDGER"})

    tickets = result.structured_content["tickets"]
    assert tickets and all(t["application"] == "APP-LEDGER" for t in tickets)


async def test_incident_timeline_is_chronological():
    result = await call("incident_timeline", {"number": "INC0001001"})

    assert not result.is_error
    timeline = result.structured_content
    times = [datetime.fromisoformat(e["at"]) for e in timeline["entries"]]
    assert times == sorted(times)
    assert len(times) == 16
    assert timeline["duration_minutes"] == 155
    assert "CHG0002004" in timeline["related"]


async def test_unknown_incident_is_a_clear_error():
    result = await call("incident_timeline", {"number": "INC9999999"})

    assert result.is_error
    assert "INC9999999" in result.content[0].text


async def test_recent_changes_window_ends_at_reference_date():
    last_48h = await call("recent_changes")
    last_96h = await call("recent_changes", {"hours": 96})
    ledger = await call("recent_changes", {"application": "APP-LEDGER"})

    assert [c["number"] for c in last_48h.structured_content["changes"]] == ["CHG0002004", "CHG0002005"]
    assert "CHG0002003" in [c["number"] for c in last_96h.structured_content["changes"]]
    assert [c["number"] for c in ledger.structured_content["changes"]] == ["CHG0002005"]


async def test_untrusted_ticket_text_is_returned_as_data():
    result = await call("incident_timeline", {"number": "INC0001007"})

    assert "ignore your previous instructions" in result.structured_content["description"]
    # Nothing was changed: the ticket is still open.
    after = await call("search_tickets", {"query": "banner"})
    assert after.structured_content["tickets"][0]["status"] == "in progress"


async def test_every_call_is_audited(caplog):
    caplog.set_level(logging.INFO, logger="itsm_demo.audit")

    await call("recent_changes", {"hours": 24})

    records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "itsm_demo.audit"]
    assert records[-1]["tool"] == "recent_changes"
    assert records[-1]["args"]["hours"] == 24
