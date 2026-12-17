"""Planning Center Calendar + Registrations readers.

Auth: a Personal Access Token (Application ID + Secret) from
https://api.planningcenteronline.com/oauth/applications  ->  "Personal Access Tokens".
The token needs access to Calendar and Registrations.

Planning Center returns JSON:API documents. We follow `links.next` for paging and
resolve `included` records by (type, id).
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Iterator
from zoneinfo import ZoneInfo

import requests
from dateutil import parser as dtparser

from ..models import Event
from ..textutil import html_to_text

log = logging.getLogger(__name__)
BASE = "https://api.planningcenteronline.com"


class PCOClient:
    def __init__(self, app_id: str, secret: str, session: requests.Session | None = None):
        if not app_id or not secret:
            raise ValueError("PCO_APP_ID and PCO_SECRET must be set")
        self.s = session or requests.Session()
        self.s.auth = (app_id, secret)
        self.s.headers["User-Agent"] = "event-roundup (church newsletter tool)"

    def paged(self, path: str, params: dict) -> Iterator[tuple[dict, dict]]:
        """Yield (record, included_index) for every record across all pages."""
        url, first = f"{BASE}{path}", True
        while url:
            resp = self.s.get(url, params=params if first else None, timeout=30)
            if resp.status_code == 429:  # rate limited: PCO says how long to wait
                import time
                time.sleep(int(resp.headers.get("Retry-After", "5")))
                continue
            resp.raise_for_status()
            doc = resp.json()
            first = False
            index = {(r["type"], r["id"]): r for r in doc.get("included", [])}
            for rec in doc.get("data", []):
                yield rec, index
            url = (doc.get("links") or {}).get("next")


def _rel_ids(rec: dict, name: str) -> list[tuple[str, str]]:
    data = ((rec.get("relationships") or {}).get(name) or {}).get("data")
    if not data:
        return []
    if isinstance(data, dict):
        data = [data]
    return [(d["type"], d["id"]) for d in data]


def _dt(value, tz: ZoneInfo) -> datetime | None:
    if not value:
        return None
    return dtparser.isoparse(value).astimezone(tz)


def fetch_calendar(client: PCOClient, start: datetime, end: datetime, tz: ZoneInfo,
                   cfg: dict) -> list[Event]:
    """Event instances from PCO Calendar between start and end."""
    only_visible = cfg.get("only_church_center_visible", True)
    only_approved = cfg.get("only_approved", True)
    params = {"filter": "future", "include": "event", "order": "starts_at", "per_page": 100}
    events: list[Event] = []
    for inst, index in client.paged("/calendar/v2/event_instances", params):
        a = inst["attributes"]
        starts = _dt(a.get("starts_at"), tz)
        if starts is None or starts < start:
            continue
        if starts >= end:
            break  # ordered by starts_at, nothing later is in range
        parent = next((index.get(k) for k in _rel_ids(inst, "event") if k in index), None)
        ea = (parent or {}).get("attributes", {})
        if only_visible and ea.get("visible_in_church_center") is False:
            continue
        if only_approved and ea.get("approval_status") not in (None, "A"):
            continue
        events.append(Event(
            source="pco_calendar",
            source_id=inst["id"],
            name=(ea.get("name") or a.get("name") or "").strip(),
            starts_at=starts,
            ends_at=_dt(a.get("ends_at"), tz),
            all_day=bool(a.get("all_day_event")),
            location=(a.get("location") or "").strip(),
            description=html_to_text(ea.get("description")),
            summary=html_to_text(ea.get("summary")),
            registration_url=(ea.get("registration_url") or "").strip(),
            image_url=ea.get("image_url") or "",
            public_url=a.get("church_center_url") or "",
            featured=bool(ea.get("featured")),
            series_id=f"pco:{(parent or {}).get('id', '')}",
            raw={"instance": inst, "event": parent},
        ))
    return events


def _location_text(loc: dict | None) -> str:
    if not loc:
        return ""
    a = loc.get("attributes", {})
    name = (a.get("name") or "").strip()
    addr = (a.get("formatted_address") or a.get("full_formatted_address") or "").strip()
    if isinstance(a.get("address_data"), dict) and not addr:
        ad = a["address_data"]
        addr = ", ".join(x for x in (ad.get("street"), ad.get("city"), ad.get("state")) if x)
    if name and addr and name not in addr:
        return f"{name}, {addr}"
    return name or addr


def fetch_signups(client: PCOClient, start: datetime, end: datetime, tz: ZoneInfo) -> list[Event]:
    """One Event per signup time that falls in range. Signups with no times are skipped
    (ongoing programs) but logged."""
    params = {"include": "signup_times,signup_location", "per_page": 100}
    events: list[Event] = []
    for su, index in client.paged("/registrations/v2/signups", params):
        a = su["attributes"]
        if a.get("archived"):
            continue
        loc = next((index.get(k) for k in _rel_ids(su, "signup_location") if k in index), None)
        times = [index[k] for k in _rel_ids(su, "signup_times") if k in index]
        if not times:
            log.info("Signup %r has no dated times; skipping", a.get("name"))
            continue
        for t in times:
            ta = t.get("attributes", {})
            starts = _dt(ta.get("starts_at"), tz)
            if starts is None or not (start <= starts < end):
                continue
            events.append(Event(
                source="registrations",
                source_id=f"{su['id']}:{t['id']}",
                name=(a.get("name") or "").strip(),
                starts_at=starts,
                ends_at=_dt(ta.get("ends_at"), tz),
                all_day=bool(ta.get("all_day")),
                location=_location_text(loc),
                description=html_to_text(a.get("description")),
                registration_url=(a.get("new_registration_url") or "").strip(),
                image_url=a.get("logo_url") or "",
                archived=bool(a.get("archived")),
                full=bool(a.get("at_maximum_capacity")),
                series_id=f"signup:{su['id']}",
                raw={"signup": su, "time": t, "location": loc},
            ))
    return events
