"""Cross-app accuracy checks. PCO Calendar is treated as the source of truth; Google
Calendar and Registrations are checked against it."""
from __future__ import annotations

import re
from datetime import datetime

import requests

from .match import _url_points_to_signup, name_similarity
from .models import Event, Issue, RoundupItem
from .textutil import normalize_name, fmt


def _fmt(dt: datetime | None) -> str:
    return fmt(dt, "%a %b %-d, %-I:%M %p") if dt else "(none)"


def _same_location(a: str, b: str) -> bool:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return na == nb
    # Room numbers etc. must agree exactly: "Room 201" is not "Room 204"
    da, db = re.findall(r"\d+", na), re.findall(r"\d+", nb)
    if da and db and set(da) != set(db) and not (set(da) <= set(db) or set(db) <= set(da)):
        return False
    return na in nb or nb in na or name_similarity(a, b) >= 0.75


LABELS = {"google": "Google Calendar", "signup": "Registrations"}


def _compare_times(item: RoundupItem, other: Event, key: str, issues: list[Issue]) -> None:
    p, label = item.primary, LABELS[key]
    if p.all_day or other.all_day:
        if p.date_key != other.date_key:
            issues.append(Issue("error", f"{key}_date_mismatch",
                                f"Date differs: PCO Calendar {p.date_key}, {label} {other.date_key}", p.name))
        return
    if p.starts_at != other.starts_at:
        issues.append(Issue("error", f"{key}_time_mismatch",
                            f"Start time differs: PCO Calendar {_fmt(p.starts_at)}, "
                            f"{label} {_fmt(other.starts_at)}", p.name))
    if p.ends_at and other.ends_at and p.ends_at != other.ends_at:
        issues.append(Issue("warning", f"{key}_end_mismatch",
                            f"End time differs: PCO Calendar {_fmt(p.ends_at)}, "
                            f"{label} {_fmt(other.ends_at)}", p.name))


def check_item(item: RoundupItem, cfg: dict) -> list[Issue]:
    p, issues = item.primary, []

    # --- Google Calendar
    if item.google is None:
        if cfg.get("require_google_match", True):
            issues.append(Issue("warning", "missing_google", "Not found on Google Calendar", p.name))
    else:
        _compare_times(item, item.google, "google", issues)
        if not _same_location(p.location, item.google.location):
            issues.append(Issue("warning", "google_location_mismatch",
                                f"Location differs: PCO Calendar \u201c{p.location or '(blank)'}\u201d, "
                                f"Google \u201c{item.google.location or '(blank)'}\u201d", p.name))
        if normalize_name(p.name) != normalize_name(item.google.name):
            issues.append(Issue("warning", "google_name_differs",
                                f"Name differs: Google calls it \u201c{item.google.name}\u201d", p.name))

    # --- Registrations
    s = item.signup
    if p.registration_url and s is None:
        issues.append(Issue("warning", "signup_not_found",
                            "PCO Calendar has a registration link but no matching signup was found "
                            "in Registrations for this date", p.name))
    if s is not None:
        _compare_times(item, s, "signup", issues)
        if s.location and not _same_location(p.location, s.location):
            issues.append(Issue("warning", "signup_location_mismatch",
                                f"Location differs: PCO Calendar \u201c{p.location or '(blank)'}\u201d, "
                                f"Registrations \u201c{s.location}\u201d", p.name))
        if s.full:
            issues.append(Issue("warning", "signup_full",
                                "Signup is at maximum capacity; email will say it's full/waitlist", p.name))
        if not s.registration_url:
            issues.append(Issue("error", "signup_no_url", "Signup has no registration URL", p.name))
        if p.registration_url and not _url_points_to_signup(p.registration_url, s) \
                and p.registration_url.rstrip("/") != s.registration_url.rstrip("/"):
            issues.append(Issue("warning", "registration_link_differs",
                                f"PCO Calendar's registration link ({p.registration_url}) doesn't point to "
                                f"the matched signup ({s.registration_url}). The email uses the signup's link.",
                                p.name))

    if cfg.get("require_registration", False) and not item.registration_url:
        issues.append(Issue("error", "no_registration", "No registration link", p.name))
    return issues


def check_links(items: list[RoundupItem], session: requests.Session | None = None) -> list[Issue]:
    s = session or requests.Session()
    issues, seen = [], {}
    for item in items:
        url = item.registration_url
        if not url:
            continue
        if url not in seen:
            try:
                r = s.get(url, timeout=20, allow_redirects=True)
                seen[url] = r.status_code
            except requests.RequestException as exc:
                seen[url] = f"{type(exc).__name__}"
        status = seen[url]
        if not (isinstance(status, int) and status < 400):
            issues.append(Issue("error", "link_broken",
                                f"Registration link didn't load ({status}): {url}", item.primary.name))
        if not url.startswith("https://"):
            issues.append(Issue("warning", "link_not_https", f"Link isn't https: {url}", item.primary.name))
    return issues


def check_unmatched(google_left: list[Event], signups_left: list[Event], cfg: dict) -> list[Issue]:
    issues = []
    ignore = [normalize_name(x) for x in cfg.get("ignore_google_events", [])]
    for g in google_left:
        if any(i and i in normalize_name(g.name) for i in ignore):
            continue
        issues.append(Issue("warning", "google_only",
                            f"On Google Calendar ({_fmt(g.starts_at)}) but not on PCO Calendar, "
                            "so it's not in the email", g.name))
    for s in signups_left:
        issues.append(Issue("warning", "signup_only",
                            f"Open signup in Registrations ({_fmt(s.starts_at)}) with no matching "
                            "PCO Calendar event, so it's not in the email", s.name))
    return issues
