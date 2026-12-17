"""Turns matched events into the email: subject, preview text, HTML and plain text."""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import brand
from .models import RoundupItem
from .textutil import truncate, fmt

TEMPLATES = Path(__file__).parent / "templates"


def fmt_time(dt: datetime) -> str:
    return fmt(dt, "%-I %p") if dt.minute == 0 else fmt(dt, "%-I:%M %p")


def when_line(item: RoundupItem) -> str:
    p = item.primary
    s, e = p.starts_at, p.ends_at
    if p.all_day:
        if e and (e - s).days > 1:
            last = e.date() if e.hour or e.minute else (e.date().fromordinal(e.date().toordinal() - 1))
            return f"{fmt(s, '%a, %b %-d')} \u2013 {fmt(last, '%a, %b %-d')}"
        return f"{fmt(s, '%A, %B %-d')} \u00b7 All day"
    if e and e.date() != s.date():
        return f"{fmt(s, '%a, %b %-d')}, {fmt_time(s)} \u2013 {fmt(e, '%a, %b %-d')}, {fmt_time(e)}"
    if e and e != s:
        same_half = s.strftime("%p") == e.strftime("%p")
        start_txt = fmt_time(s).replace(" " + s.strftime("%p"), "") if same_half else fmt_time(s)
        return f"{fmt(s, '%A, %B %-d')} \u00b7 {start_txt}\u2013{fmt_time(e)}"
    return f"{fmt(s, '%A, %B %-d')} \u00b7 {fmt_time(s)}"


def time_line(item: RoundupItem) -> str:
    """Card line under a day heading: just the time, unless the event spans days."""
    full = when_line(item)
    p = item.primary
    multi_day = p.ends_at and p.ends_at.date() != p.starts_at.date() and not (
        p.all_day and (p.ends_at - p.starts_at).days <= 1)
    if multi_day:
        return full
    return full.split(" \u00b7 ", 1)[1] if " \u00b7 " in full else full


@dataclass
class Rendered:
    subject: str
    preview_text: str
    html: str
    plain: str
    blurbs: dict[str, str]   # primary.source_id -> blurb used (for proofing)


def build_view(items: list[RoundupItem], cfg: dict) -> dict:
    copy = cfg.get("copy", {})
    limit = int(copy.get("description_max_chars", 220))
    days: "OrderedDict[str, list]" = OrderedDict()
    blurbs = {}
    for it in sorted(items, key=lambda i: i.primary.starts_at):
        blurb = truncate(it.blurb, limit) if it.blurb else ""
        blurbs[it.primary.source_id] = blurb
        full = bool(it.signup and it.signup.full)
        reg = it.registration_url
        days.setdefault(f"{fmt(it.primary.starts_at, '%A, %B %-d')}", []).append({
            "name": it.primary.name,
            "when": time_line(it),
            "location": it.primary.location,
            "blurb": blurb,
            "image_url": it.primary.image_url or (it.signup.image_url if it.signup else ""),
            "button_url": reg or it.primary.public_url,
            "button_label": (copy.get("full_button", "Join the waitlist") if full and reg
                             else copy.get("register_button", "Register") if reg
                             else copy.get("details_button", "Details") if it.primary.public_url else ""),
            "full": full,
        })
    return {"days": days, "blurbs": blurbs}


class _SafeFields(dict):
    """Leaves unknown {placeholders} as typed instead of crashing."""
    def __missing__(self, key):
        return "{" + key + "}"


def range_label(start: datetime, last: datetime, short: bool = False) -> str:
    """'January 3', 'January 3\u201317', 'January 28 \u2013 February 14', 'Dec 28, 2026 \u2013 Jan 3, 2027'."""
    m = "%b" if short else "%B"
    if start.date() == last.date():
        return fmt(start, f"{m} %-d, %Y" if short else "%A, %B %-d")
    if start.year != last.year:
        return f"{fmt(start, f'{m} %-d, %Y')} \u2013 {fmt(last, f'{m} %-d, %Y')}"
    year = fmt(last, ", %Y") if short else ""
    if start.month == last.month:
        return f"{fmt(start, f'{m} %-d')}\u2013{fmt(last, '%-d')}{year}"
    return f"{fmt(start, f'{m} %-d')} \u2013 {fmt(last, f'{m} %-d')}{year}"


def render(items: list[RoundupItem], cfg: dict, start: datetime, last: datetime | None = None,
           assets: dict[str, str] | None = None) -> Rendered:
    from .pipeline import is_standard_week
    copy = cfg.get("copy", {})
    church = cfg.get("church_name", "Our Church")
    view = build_view(items, cfg)
    last = last or start + timedelta(days=int(cfg.get("days_ahead", 7)) - 1)
    week_of = fmt(start, "%B %-d")
    dates = range_label(start, last)
    weekly = is_standard_week(cfg, start, last + timedelta(seconds=1))
    heading = f"week of {week_of}" if weekly else dates
    names = [it.primary.name for it in sorted(items, key=lambda i: i.primary.starts_at)]
    fields = _SafeFields(church=church, week_of=week_of, dates=dates, heading=heading, count=len(items),
                         first=names[0] if names else "", more=max(0, len(names) - 1))
    fields["and_more"] = f" + {fields['more']} more" if fields["more"] else ""
    ctx = {
        "church": church,
        "intro": copy.get("intro", "").format_map(fields),
        "closing": copy.get("closing", "").format_map(fields),
        "days": view["days"],
        "heading": heading,
        "week_of": week_of,
        "c": {"blue": copy.get("brand_color") or brand.ROYAL_BLUE, "gray": brand.LIGHT_COOL_GRAY,
              "red": brand.BOLD_RED, "green": brand.LAWN_GREEN, "ink": brand.INK},
        "f": {"serif": brand.SERIF, "sans": brand.SANS},
        "a": (assets or {}) if copy.get("use_brand_artwork", True) else {},
        "website": cfg.get("website", ""),
        "website_label": re.sub(r"^https?://(www\.)?", "", cfg.get("website", "")).rstrip("/"),
        "show_images": copy.get("show_images", False),
    }
    subject = copy.get("subject", "Coming up at {church}: {first}{and_more}").format_map(fields)
    preview = copy.get("preview_text", "{first} and more \u2014 register today").format_map(fields)
    preview = truncate(preview if names else f"News from {church}", 140)

    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]),
                      trim_blocks=True, lstrip_blocks=True)
    html = env.get_template("newsletter.html.j2").render(**ctx)
    env_txt = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=False,
                          trim_blocks=True, lstrip_blocks=True)
    plain = env_txt.get_template("newsletter.txt.j2").render(**ctx)
    return Rendered(subject=subject, preview_text=preview, html=html, plain=plain, blurbs=view["blurbs"])
