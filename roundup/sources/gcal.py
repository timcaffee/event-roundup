"""Google Calendar reader.

Uses the calendar's "Secret address in iCal format" (Google Calendar -> Settings ->
your calendar -> Integrate calendar). No Google Cloud project needed. Recurring
events are expanded. Treat that URL like a password.
"""
from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events
import requests

from ..models import Event
from ..textutil import html_to_text


def _as_dt(value, tz: ZoneInfo) -> tuple[datetime, bool]:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=tz)
        return value.astimezone(tz), False
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0), tzinfo=tz), True
    raise TypeError(f"Unexpected date value {value!r}")


def parse_ics(ics_text: str | bytes, start: datetime, end: datetime, tz: ZoneInfo,
              calendar_label: str = "google") -> list[Event]:
    cal = icalendar.Calendar.from_ical(ics_text)
    events = []
    for comp in recurring_ical_events.of(cal).between(start, end):
        if str(comp.get("STATUS", "")).upper() == "CANCELLED":
            continue
        starts, all_day = _as_dt(comp.decoded("DTSTART"), tz)
        ends = None
        if comp.get("DTEND"):
            ends, _ = _as_dt(comp.decoded("DTEND"), tz)
        events.append(Event(
            source="google_calendar",
            source_id=f"{calendar_label}:{comp.get('UID')}:{starts.isoformat()}",
            name=str(comp.get("SUMMARY", "")).strip(),
            starts_at=starts,
            ends_at=ends,
            all_day=all_day,
            location=str(comp.get("LOCATION", "")).strip(),
            description=html_to_text(str(comp.get("DESCRIPTION", ""))),
            public_url=str(comp.get("URL", "")),
            series_id=f"{calendar_label}:{comp.get('UID')}",
        ))
    return sorted(events, key=lambda e: e.starts_at)


def fetch_google(ics_urls: list[str], start: datetime, end: datetime, tz: ZoneInfo) -> list[Event]:
    events: list[Event] = []
    for i, url in enumerate(ics_urls):
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        events.extend(parse_ics(resp.content, start, end, tz, calendar_label=f"gcal{i}"))
    return sorted(events, key=lambda e: e.starts_at)
