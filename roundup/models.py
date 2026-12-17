"""Shared data shapes. Every source is converted into these so they can be compared."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Event:
    source: str                    # "pco_calendar" | "google_calendar" | "registrations"
    source_id: str
    name: str
    starts_at: datetime            # timezone-aware, converted to the church's timezone
    ends_at: Optional[datetime] = None
    all_day: bool = False
    location: str = ""
    description: str = ""          # plain text
    summary: str = ""              # short blurb if the source has one
    registration_url: str = ""
    image_url: str = ""
    public_url: str = ""           # Church Center page, Google event link, etc.
    # Registrations-only fields
    archived: bool = False
    full: bool = False
    featured: bool = False         # PCO Calendar "featured" flag
    series_id: str = ""
    skip_reason: str = ""          # e.g. "Hidden from Church Center": shown, but not ticked by default            # PCO event id / Google UID shared by every occurrence
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def key(self) -> str:
        """Stable id for remembering a choice about this exact occurrence."""
        return f"{self.source}:{self.source_id}"

    @property
    def date_key(self) -> str:
        return self.starts_at.date().isoformat()


@dataclass
class Issue:
    severity: str                  # "error" blocks the Mailchimp draft; "warning" doesn't
    check: str                     # short machine name, e.g. "time_mismatch"
    message: str
    event_name: str = ""

    def __str__(self) -> str:
        prefix = f"[{self.event_name}] " if self.event_name else ""
        return f"{self.severity.upper()}: {prefix}{self.message}"


@dataclass
class RoundupItem:
    """One event as it will appear in the email, with every source we matched it to."""
    primary: Event                                  # PCO Calendar event (the source of truth)
    google: Optional[Event] = None
    signup: Optional[Event] = None
    issues: list[Issue] = field(default_factory=list)

    @property
    def registration_url(self) -> str:
        if self.signup and self.signup.registration_url:
            return self.signup.registration_url
        return self.primary.registration_url

    @property
    def blurb(self) -> str:
        for text in (self.primary.summary, self.signup.summary if self.signup else "",
                     self.primary.description, self.signup.description if self.signup else ""):
            if text and text.strip():
                return text.strip()
        return ""
