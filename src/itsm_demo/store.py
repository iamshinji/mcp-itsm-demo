"""Read-only queries over the fictional ticket base.

This module knows nothing about MCP: it loads the JSON file once and answers
questions about it. Nothing here can modify a ticket.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Any

PRIORITIES = ("P1", "P2", "P3", "P4")


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"\W+", text.lower()) if len(w) >= 2]


class TicketNotFound(LookupError):
    """Raised when a ticket number does not exist in the base."""


class TicketStore:
    def __init__(self, data: dict[str, Any]) -> None:
        self.as_of: datetime = datetime.fromisoformat(data["as_of"])
        self._tickets: dict[str, dict[str, Any]] = {t["number"]: t for t in data["tickets"]}

    @classmethod
    def load(cls, path: str | Path | None = None) -> TicketStore:
        """Load the packaged demo data, or another file with the same layout."""
        if path is None:
            text = resources.files("itsm_demo").joinpath("data", "tickets.json").read_text(encoding="utf-8")
        else:
            text = Path(path).read_text(encoding="utf-8")
        return cls(json.loads(text))

    def get(self, number: str) -> dict[str, Any]:
        ticket = self._tickets.get(number.strip().upper())
        if ticket is None:
            raise TicketNotFound(number)
        return ticket

    def search(
        self,
        query: str,
        *,
        ticket_type: str | None = None,
        application: str | None = None,
        priority: str | None = None,
        status: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Tickets matching at least one query word, best matches first.

        A word found in the title counts three times, in the description twice,
        in the journal once. Matching is case-insensitive and accepts partial
        words ("timeout" matches "timeouts").
        """
        terms = _words(query)
        results: list[tuple[int, datetime, dict[str, Any]]] = []
        for ticket in self._tickets.values():
            if ticket_type and ticket["type"] != ticket_type:
                continue
            if application and ticket["application"].lower() != application.strip().lower():
                continue
            if priority and ticket.get("priority") != priority:
                continue
            if status and ticket["status"].lower() != status.strip().lower():
                continue
            title = ticket["title"].lower()
            description = ticket["description"].lower()
            journal = " ".join(e["entry"] for e in ticket["journal"]).lower()
            score = sum(3 * (t in title) + 2 * (t in description) + (t in journal) for t in terms)
            if score:
                results.append((score, self._date(ticket), ticket))
        results.sort(key=lambda r: (r[0], r[1]), reverse=True)
        return [ticket for _, _, ticket in results[:limit]]

    def timeline(self, number: str) -> dict[str, Any]:
        """An incident with its journal sorted chronologically."""
        ticket = self.get(number)
        if ticket["type"] != "incident":
            raise ValueError(f"{ticket['number']} is a {ticket['type']}, not an incident")
        entries = sorted(ticket["journal"], key=lambda e: datetime.fromisoformat(e["at"]))
        opened, resolved = _parse(ticket["opened_at"]), _parse(ticket["resolved_at"])
        duration = int((resolved - opened).total_seconds() // 60) if opened and resolved else None
        return {**ticket, "journal": entries, "duration_minutes": duration}

    def recent_changes(self, *, hours: int = 48, application: str | None = None) -> list[dict[str, Any]]:
        """Changes implemented during the `hours` before the reference time, newest first."""
        since = self.as_of - timedelta(hours=hours)
        changes = []
        for ticket in self._tickets.values():
            implemented = _parse(ticket.get("implemented_at"))
            if ticket["type"] != "change" or implemented is None:
                continue
            if application and ticket["application"].lower() != application.strip().lower():
                continue
            if since <= implemented <= self.as_of:
                changes.append((implemented, ticket))
        changes.sort(key=lambda c: c[0], reverse=True)
        return [ticket for _, ticket in changes]

    @staticmethod
    def _date(ticket: dict[str, Any]) -> datetime:
        return _parse(ticket.get("opened_at") or ticket.get("implemented_at") or ticket.get("planned_start"))
