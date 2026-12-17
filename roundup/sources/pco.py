"""Planning Center Calendar + Registrations readers.

Auth: a Personal Access Token (Application ID + Secret) from
https://api.planningcenteronline.com/oauth/applications  ->  "Personal Access Tokens".
The token needs access to Calendar and Registrations.

Planning Center returns JSON:API documents. We follow `links.next` for paging and
resolve `included` records by (type, id).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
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


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


def _calendar_pages(client: PCOClient, start: datetime, end: datetime):
    """Yield one page of (instance, included_index) pairs at a time.

    First asks Planning Center for just the date range. If it won't take that query,
    falls back to every not-yet-ended instance in date order.
    """
    ranged = {"include": "event", "order": "starts_at", "per_page": 100,
              "where[ends_at][gte]": _iso_utc(start), "where[starts_at][lt]": _iso_utc(end)}
    fallback = {"filter": "future", "include": "event", "order": "starts_at", "per_page": 100}
    for params in (ranged, fallback):
        page, page_index, first = [], None, True
        try:
            for rec, index in client.paged("/calendar/v2/event_instances", params):
                if first and params is ranged:
                    first = False
                    ends = (rec.get("attributes") or {}).get("ends_at")
                    if ends and dtparser.isoparse(ends) < start - timedelta(days=1):
                        log.info("Planning Center ignored the date-range query; scanning upcoming events instead")
                        break  # go to the fallback below
                if index is not page_index and page:
                    yield page
                    page = []
                page_index = index
                page.append((rec, index))
            else:
                if page:
                    yield page
                if page_index is not None or params is fallback:
                    return
                # nothing came back from the ranged query: double-check the slow way
        except requests.HTTPError as exc:
            if params is fallback or exc.response is None or exc.response.status_code not in (400, 422):
                raise
            log.info("Planning Center didn't accept the date-range query; scanning upcoming events instead")


def skip_reason(inst_attrs: dict, event_attrs: dict, cfg: dict) -> str:
    """Why an event shouldn't be suggested by default ('' = no reason)."""
    if inst_attrs.get("canceled") or inst_attrs.get("canceled_at"):
        return "Canceled in PCO Calendar"
    status = event_attrs.get("approval_status")
    if cfg.get("only_approved", True) and status not in (None, "A"):
        return {"P": "Pending approval in PCO Calendar", "R": "Rejected in PCO Calendar"}.get(
            status, f"Not approved in PCO Calendar ({status})")
    if cfg.get("only_church_center_visible", True) and event_attrs.get("visible_in_church_center") is False:
        return "Hidden from Church Center"
    return ""


def fetch_calendar(client: PCOClient, start: datetime, end: datetime, tz: ZoneInfo,
                   cfg: dict) -> list[Event]:
    """Every event instance in PCO Calendar that overlaps [start, end).

    Nothing is silently dropped: events that are canceled, pending approval or hidden from
    Church Center come back with `skip_reason` set, so the app can show them unticked.
    """
    events: list[Event] = []
    seen: set[str] = set()
    for page in _calendar_pages(client, start, end):
        in_order, prev, last_start = True, None, None
        for inst, index in page:
            a = inst["attributes"]
            starts = _dt(a.get("starts_at"), tz)
            if starts is None:
                continue
            if prev and starts < prev:
                in_order = False
            prev = last_start = starts
            ends = _dt(a.get("ends_at"), tz)
            # overlap, so events already under way (a retreat that began Friday) are kept
            if not (starts < end and (ends or starts) > start) and not (start <= starts < end):
                continue
            if inst["id"] in seen:
                continue
            seen.add(inst["id"])
            parent = next((index.get(k) for k in _rel_ids(inst, "event") if k in index), None)
            ea = (parent or {}).get("attributes", {})
            events.append(Event(
                source="pco_calendar",
                source_id=inst["id"],
                # an instance can be renamed on its own; it defaults to the event's name
                name=(a.get("name") or ea.get("name") or "").strip(),
                starts_at=starts,
                ends_at=ends,
                all_day=bool(a.get("all_day_event")),
                location=(a.get("location") or "").strip(),
                description=html_to_text(ea.get("description")),
                summary=html_to_text(ea.get("summary")),
                registration_url=(ea.get("registration_url") or "").strip(),
                image_url=ea.get("image_url") or "",
                public_url=a.get("church_center_url") or "",
                featured=bool(ea.get("featured")),
                series_id=f"pco:{(parent or {}).get('id', '')}",
                skip_reason=skip_reason(a, ea, cfg),
                raw={"instance": inst, "event": parent},
            ))
        # Only stop early when this whole page was in date order and has passed the end date.
        if in_order and last_start is not None and last_start >= end:
            break
    return sorted(events, key=lambda e: e.starts_at)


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
