"""Suggests which events belong in the email, with the reasons shown to the user.

Every event found in the date range becomes a Candidate, whether it came from PCO Calendar
(matched to Google/Registrations), only from Registrations, or only from Google Calendar.
Each gets a score from simple, explainable rules; candidates at or above the threshold are
pre-ticked. The user's earlier choices for an event with the same name count too.

All weights can be changed under `suggestions:` in the settings file.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from .models import Event, RoundupItem
from .textutil import normalize_name

DEFAULTS = {
    "threshold": 2,
    "routine_min_dates": 3,           # seen on this many dates in the next 5 weeks = routine
    "internal_keywords": ["staff", "elders", "elder board", "deacons", "board meeting", "rehearsal",
                          "practice", "setup", "set up", "teardown", "cleaning", "walkthrough",
                          "planning meeting", "office hours", "private", "band", "tech team"],
    "weights": {
        "base": 1, "registration_open": 3, "registration_full": -2, "featured": 2,
        "has_description": 1, "no_description": -1, "multi_day": 1, "routine": -4,
        "internal": -5, "signup_only": 0, "skipped_in_pco": -8, "canceled": -30, "google_only": -2, "past_include": 5, "past_exclude": -6,
    },
}


@dataclass
class Candidate:
    item: RoundupItem
    origin: str                    # "pco" | "signup" | "google"
    score: int = 0
    reasons: list[tuple[str, str]] = field(default_factory=list)   # (+/-, text)
    suggested: bool = False

    @property
    def key(self) -> str:
        return self.item.primary.key

    @property
    def name_key(self) -> str:
        return normalize_name(self.item.primary.name)

    def as_dict(self) -> dict:
        p = self.item.primary
        from .render import time_line
        return {
            "key": self.key, "name": p.name, "origin": self.origin,
            "date": p.starts_at.date().isoformat(),
            "day": p.starts_at.strftime("%A, %B ") + str(p.starts_at.day),
            "time": time_line(self.item), "location": p.location,
            "has_registration": bool(self.item.registration_url),
            "full": bool(self.item.signup and self.item.signup.full),
            "on": {"pco": self.origin == "pco", "google": bool(self.item.google) or self.origin == "google",
                   "registrations": bool(self.item.signup) or self.origin == "signup"},
            "score": self.score, "suggested": self.suggested, "skip_reason": p.skip_reason,
            "reasons": [{"sign": s, "text": t} for s, t in self.reasons],
        }


def settings_for(cfg: dict) -> dict:
    user = cfg.get("suggestions") or {}
    merged = {**DEFAULTS, **{k: v for k, v in user.items() if k != "weights"}}
    merged["weights"] = {**DEFAULTS["weights"], **(user.get("weights") or {})}
    return merged


def occurrence_counts(events: list[Event]) -> dict[str, int]:
    """name -> number of distinct dates it appears on (used to spot weekly routines)."""
    dates: dict[str, set] = defaultdict(set)
    for e in events:
        dates[normalize_name(e.name)].add(e.date_key)
    return {k: len(v) for k, v in dates.items()}


def build_candidates(items: list[RoundupItem], google_left: list[Event], signups_left: list[Event],
                     cfg: dict) -> list[Candidate]:
    ignore = [normalize_name(x) for x in (cfg.get("checks") or {}).get("ignore_google_events", [])]
    cands = [Candidate(item=i, origin="pco") for i in items]
    for s in signups_left:
        cands.append(Candidate(item=RoundupItem(primary=s, signup=s), origin="signup"))
    for g in google_left:
        if any(x and x in normalize_name(g.name) for x in ignore):
            continue
        cands.append(Candidate(item=RoundupItem(primary=g, google=g), origin="google"))
    return sorted(cands, key=lambda c: c.item.primary.starts_at)


def score(cands: list[Candidate], cfg: dict, counts: dict[str, int],
          history: dict[str, str] | None = None) -> list[Candidate]:
    sc = settings_for(cfg)
    w = sc["weights"]
    keywords = [k.lower() for k in sc["internal_keywords"]]
    history = history or {}
    only_with_reg = not cfg.get("include_events_without_registration", True)

    for c in cands:
        p, item = c.item.primary, c.item
        pts, why = w["base"], []

        def add(points: int, text: str):
            nonlocal pts
            if points:
                pts += points
                why.append(("+" if points > 0 else "-", text))

        if p.skip_reason:
            add(w["canceled"] if p.skip_reason.startswith("Canceled") else w["skipped_in_pco"], p.skip_reason)
        full = bool(item.signup and item.signup.full)
        if item.registration_url and not full:
            add(w["registration_open"], "Registration is open")
        elif full:
            add(w["registration_full"], "Registration is full")
        if p.featured:
            add(w["featured"], "Featured in PCO Calendar")
        if (item.blurb or "").strip():
            add(w["has_description"], "Has a description")
        else:
            add(w["no_description"], "No description")
        if p.ends_at and p.ends_at.date() > p.starts_at.date() and not p.all_day:
            add(w["multi_day"], "Multi-day event")
        elif p.all_day and p.ends_at and (p.ends_at - p.starts_at).days > 1:
            add(w["multi_day"], "Multi-day event")
        times = counts.get(c.name_key, 1)
        if times >= sc["routine_min_dates"] and not item.registration_url:
            add(w["routine"], f"Happens regularly ({times} times in the next 5 weeks)")
        lname = p.name.lower()
        hit = next((k for k in keywords if k in lname), None)
        if hit:
            add(w["internal"], f"Looks internal (\u201c{hit}\u201d)")
        if c.origin == "signup":
            pts += w["signup_only"]
            why.append(("-", "Open signup, but not on PCO Calendar"))
        elif c.origin == "google":
            add(w["google_only"], "Only on Google Calendar")
        past = history.get(c.name_key)
        if past == "include":
            add(w["past_include"], "You included it last time")
        elif past == "exclude":
            add(w["past_exclude"], "You left it out last time")

        c.score, c.reasons = pts, why
        c.suggested = ((pts >= sc["threshold"] or (past == "include" and p.skip_reason))
                       and not (only_with_reg and not item.registration_url)
                       and not p.skip_reason.startswith("Canceled"))
    return cands


def remember(history: dict[str, str], cands: list[Candidate], selected: set[str]) -> dict[str, str]:
    """Record what the user chose, by event name, for next time."""
    out = dict(history)
    for c in cands:
        out[c.name_key] = "include" if c.key in selected else "exclude"
    # keep the file small: most recent 400 names
    return dict(list(out.items())[-400:])


def default_selection(cands: list[Candidate]) -> set[str]:
    return {c.key for c in cands if c.suggested}

