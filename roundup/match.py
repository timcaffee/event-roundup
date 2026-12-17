"""Pair each PCO Calendar event with its Google Calendar event and its Registrations signup."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .models import Event, RoundupItem
from .textutil import normalize_name


def name_similarity(a: str, b: str, aliases: dict[str, str] | None = None) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if aliases:
        amap = {normalize_name(k): normalize_name(v) for k, v in aliases.items()}
        na, nb = amap.get(na, na), amap.get(nb, nb)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    overlap = len(ta & tb) / max(1, min(len(ta), len(tb)))  # one name contained in the other
    return max(ratio, overlap * 0.95)


def _signup_id(e: Event) -> str:
    return e.source_id.split(":")[0]


def _url_points_to_signup(url: str, signup: Event) -> bool:
    sid = _signup_id(signup)
    return bool(url) and bool(re.search(rf"(?<!\d){re.escape(sid)}(?!\d)", url))


def _best(primary: Event, candidates: list[Event], threshold: float,
          aliases: dict[str, str] | None) -> Event | None:
    best, best_key = None, None
    for c in candidates:
        if c.date_key != primary.date_key:
            continue
        sim = name_similarity(primary.name, c.name, aliases)
        if sim < threshold:
            continue
        gap = abs((c.starts_at - primary.starts_at).total_seconds())
        key = (sim, -gap)
        if best_key is None or key > best_key:
            best, best_key = c, key
    return best


def match_events(pco: list[Event], google: list[Event], signups: list[Event],
                 threshold: float = 0.6, aliases: dict[str, str] | None = None
                 ) -> tuple[list[RoundupItem], list[Event], list[Event]]:
    """Returns (items, unmatched_google, unmatched_signups)."""
    g_left, s_left = list(google), list(signups)
    items: list[RoundupItem] = []
    for ev in sorted(pco, key=lambda e: e.starts_at):
        item = RoundupItem(primary=ev)
        g = _best(ev, g_left, threshold, aliases)
        if g:
            item.google = g
            g_left.remove(g)
        # A registration link that names the signup's id is the strongest evidence.
        s = next((c for c in s_left if c.date_key == ev.date_key
                  and _url_points_to_signup(ev.registration_url, c)), None)
        s = s or _best(ev, s_left, threshold, aliases)
        if s:
            item.signup = s
            s_left.remove(s)
        items.append(item)
    return items, g_left, s_left
