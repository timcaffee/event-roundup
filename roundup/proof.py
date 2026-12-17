"""Proofreading: checks the copy that will go into the email.

- spelling (lowercase words only, so names of people/ministries aren't flagged;
  add words to the custom word list to silence false alarms)
- repeated words, spacing, ALL-CAPS shouting
- day/date/time mentioned in a description that disagrees with the actual event
- leftovers in the finished email (template tags, "None", empty links)
"""
from __future__ import annotations

import re
from datetime import datetime

from .textutil import fmt
from .models import Issue, RoundupItem

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", re.I)
_MONTH_DAY = re.compile(r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) +
                        r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.I)
_SLASH_DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/\d{2,4})?\b")
_REPEAT = re.compile(r"\b(\w+)\s+\1\b", re.I)
_WORD = re.compile(r"(?<![\w@/.])([a-z][a-z']{2,})(?![\w@/])")
_CAPS = re.compile(r"\b[A-Z]{5,}\b")
_RELATIVE_WEEK = re.compile(r"\b(next|this|every|each|following)\s+(" + "|".join(WEEKDAYS) + r")s?\b", re.I)


def _spellchecker(extra_words: list[str] | None):
    try:
        from spellchecker import SpellChecker
    except ImportError:
        return None
    sc = SpellChecker()
    words = [w.strip().lower() for w in (extra_words or []) if w.strip() and not w.startswith("#")]
    if words:
        sc.word_frequency.load_words(words)
    return sc


def check_text(text: str, label: str, event_name: str, sc) -> list[Issue]:
    issues = []
    if not text:
        return issues
    for m in _REPEAT.finditer(text):
        if not m.group(1).isdigit():
            issues.append(Issue("warning", "repeated_word",
                                f"Repeated word \u201c{m.group(0)}\u201d in {label}", event_name))
    if re.search(r"[^\s.]  +\S", text):  # two spaces after a period is a style choice, not flagged
        issues.append(Issue("warning", "double_space", f"Double space in {label}", event_name))
    if re.search(r"\s[,.;:!?](\s|$)", text):
        issues.append(Issue("warning", "space_before_punct", f"Space before punctuation in {label}", event_name))
    for m in _CAPS.finditer(text):
        issues.append(Issue("warning", "all_caps", f"ALL CAPS \u201c{m.group(0)}\u201d in {label}", event_name))
    if sc is not None:
        unknown = sc.unknown([w.strip("'") for w in _WORD.findall(text)])
        for w in sorted(unknown):
            if not w or len(w) < 3:
                continue
            suggestion = sc.correction(w)
            hint = f" (did you mean \u201c{suggestion}\u201d?)" if suggestion and suggestion != w else ""
            issues.append(Issue("warning", "spelling", f"Possible misspelling \u201c{w}\u201d in {label}{hint}",
                                event_name))
    return issues


def _to_minutes(h: int, m: int, ampm: str) -> int:
    pm = ampm.lower().startswith("p")
    h = h % 12 + (12 if pm else 0)
    return h * 60 + m


def check_facts_in_text(text: str, label: str, item: RoundupItem) -> list[Issue]:
    """Flags a weekday, date or time written in the copy that disagrees with the event."""
    p, issues = item.primary, []
    if not text:
        return issues
    start: datetime = p.starts_at
    lower = text.lower()

    # Weekdays: skip recurring phrasing like "every Sunday" and "next Tuesday" (often a follow-up)
    stripped = _RELATIVE_WEEK.sub("", lower)
    actual_day = WEEKDAYS[start.weekday()]
    # Multi-day events may mention any day they span
    span_days = {start.weekday()}
    if p.ends_at and p.ends_at > start:
        n = min(6, (p.ends_at.date() - start.date()).days)
        span_days |= {(start.weekday() + i) % 7 for i in range(n + 1)}
    for day in WEEKDAYS:
        if re.search(rf"\b{day}\b", stripped) and WEEKDAYS.index(day) not in span_days:
            issues.append(Issue("error", "weekday_mismatch",
                                f"{label} mentions {day.title()} but the event is on "
                                f"{actual_day.title()} {fmt(start, '%b %-d')}", p.name))

    valid_dates = {(start.month, start.day)}
    if p.ends_at:
        valid_dates.add((p.ends_at.month, p.ends_at.day))
    for m in _MONTH_DAY.finditer(text):
        mon, day = MONTHS[m.group(1).lower()], int(m.group(2))
        if (mon, day) not in valid_dates and 1 <= day <= 31:
            issues.append(Issue("error", "date_mismatch",
                                f"{label} mentions \u201c{m.group(0)}\u201d but the event is {fmt(start, '%b %-d')}",
                                p.name))
    for m in _SLASH_DATE.finditer(text):
        mon, day = int(m.group(1)), int(m.group(2))
        if 1 <= mon <= 12 and 1 <= day <= 31 and (mon, day) not in valid_dates:
            issues.append(Issue("warning", "date_mismatch",
                                f"{label} mentions \u201c{m.group(0)}\u201d but the event is {fmt(start, '%-m/%-d')}",
                                p.name))

    if not p.all_day:
        valid = {start.hour * 60 + start.minute}
        if p.ends_at:
            valid.add(p.ends_at.hour * 60 + p.ends_at.minute)
        for m in _TIME.finditer(text):
            mins = _to_minutes(int(m.group(1)), int(m.group(2) or 0), m.group(3))
            if mins not in valid:
                issues.append(Issue("warning", "time_mention_mismatch",
                                    f"{label} mentions \u201c{m.group(0).strip()}\u201d; event runs "
                                    f"{fmt(start, '%-I:%M %p')}" + (f"\u2013{fmt(p.ends_at, '%-I:%M %p')}" if p.ends_at else ""),
                                    p.name))
    return issues


def proof_items(items: list[RoundupItem], blurbs: dict[str, str], extra_words: list[str] | None) -> list[Issue]:
    sc = _spellchecker(extra_words)
    issues = []
    for item in items:
        name = item.primary.name
        blurb = blurbs.get(item.primary.source_id, "")
        if not blurb:
            issues.append(Issue("warning", "no_description",
                                "No summary or description in PCO Calendar or Registrations", name))
        issues += check_text(name, "title", name, sc)
        issues += check_text(blurb, "description", name, sc)
        issues += check_facts_in_text(blurb, "Description", item)
    return issues


def proof_rendered(html: str, plain: str) -> list[Issue]:
    issues = []
    for token in ("{{", "}}", "{%", "%}"):
        if token in html:
            issues.append(Issue("error", "template_leftover", f"Unrendered template text {token!r} in email"))
    if re.search(r"(^|\|\s|:\s)None\s*$", plain, re.M) or re.search(r">\s*None\s*<", html):
        issues.append(Issue("error", "none_in_copy", "The word 'None' appears in the email (missing data?)"))
    if re.search(r'href="\s*"', html):
        issues.append(Issue("error", "empty_link", "Email contains an empty link"))
    return issues
