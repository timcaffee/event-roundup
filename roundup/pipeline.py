"""The whole job as one function, shared by the command line and the desktop app."""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import yaml

from . import brand, proof, verify
from .match import match_events
from .models import Issue, RoundupItem
from .render import Rendered, range_label, render
from .report import build_json, build_report
from .sources import gcal, pco
from .textutil import fmt

log = logging.getLogger("roundup")


def data_dir() -> Path:
    """Bundled data folder, whether running from source or from a packaged app."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    packaged = base / "roundup" / "data"
    return packaged if packaged.exists() else Path(__file__).resolve().parent / "data"


def default_config() -> dict:
    return yaml.safe_load((data_dir() / "defaults.yaml").read_text(encoding="utf-8")) or {}


def bundled_words() -> list[str]:
    return (data_dir() / "custom_words.txt").read_text(encoding="utf-8").splitlines()


MAX_RANGE_DAYS = 366


def _parse_date(value: str, label: str) -> date:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{label} date \u201c{value}\u201d isn't a valid date (use YYYY-MM-DD)") from None


def window_for(cfg: dict, tz: ZoneInfo, start_arg: str | None,
               end_arg: str | None = None) -> tuple[datetime, datetime]:
    """Returns (start, end) where end is exclusive (midnight after the last day).

    start_arg/end_arg are YYYY-MM-DD. end_arg is the last day to include. With no start,
    the window begins on the next window_start_weekday; with no end, it runs days_ahead days.
    """
    if start_arg:
        start_date = _parse_date(start_arg, "Start")
    else:
        today = datetime.now(tz).date()
        wd = int(cfg.get("window_start_weekday", 6))  # 0=Mon .. 6=Sun
        start_date = today + timedelta(days=(wd - today.weekday()) % 7 or 7)
    if end_arg:
        last_date = _parse_date(end_arg, "End")
    else:
        last_date = start_date + timedelta(days=int(cfg.get("days_ahead", 7)) - 1)
    if last_date < start_date:
        raise ValueError("The end date is before the start date")
    if (last_date - start_date).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"Pick a range of {MAX_RANGE_DAYS} days or less")
    start = datetime.combine(start_date, time(0, 0), tzinfo=tz)
    end = datetime.combine(last_date + timedelta(days=1), time(0, 0), tzinfo=tz)
    return start, end


def is_standard_week(cfg: dict, start: datetime, end: datetime) -> bool:
    return ((end - start).days == 7 and int(cfg.get("days_ahead", 7)) == 7
            and start.weekday() == int(cfg.get("window_start_weekday", 6)))


@dataclass
class RunResult:
    window: tuple[datetime, datetime]
    items: list[RoundupItem]
    general: list[Issue]
    rendered: Rendered
    campaign: dict | None
    blocked: str
    out_dir: Path
    counts: dict = field(default_factory=dict)
    candidates: list = field(default_factory=list)
    left_out: list = field(default_factory=list)
    asset_cache: dict = field(default_factory=dict)

    @property
    def all_issues(self) -> list[Issue]:
        return self.general + [i for it in self.items for i in it.issues]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.all_issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.all_issues if i.severity == "warning"]

    @property
    def report_path(self) -> Path:
        return self.out_dir / "report.html"


@dataclass
class Gathered:
    window: tuple[datetime, datetime]          # (start, last moment of last day)
    window_end: datetime                       # exclusive end
    standard_week: bool
    candidates: list                           # list[suggest.Candidate], sorted by time
    general: list[Issue]
    counts: dict


def gather(cfg: dict, secrets: dict, *, start: str | None = None, end: str | None = None,
           sample: bool = False, history: dict[str, str] | None = None,
           progress: Callable[[str], None] = lambda msg: None) -> Gathered:
    """Reads the three apps, matches events across them and scores every event found."""
    from . import suggest
    tz = ZoneInfo(cfg.get("timezone") or "America/Chicago")
    if sample and not start:
        start = "2027-01-03"
    win_start, win_end = window_for(cfg, tz, start, end)
    last_day = win_end - timedelta(seconds=1)
    progress(f"Window: {fmt(win_start, '%a %b %-d')} to {fmt(last_day, '%a %b %-d, %Y')}")
    # Look 5 weeks ahead too, to tell one-off events from weekly routines
    scan_end = max(win_end, win_start + timedelta(days=35))
    inside = lambda evs: [e for e in evs if win_start <= e.starts_at < win_end]

    general: list[Issue] = []
    if sample:
        from .sample import SampleSession
        sdir = data_dir() / "sample_data"
        client = pco.PCOClient("sample", "sample", session=SampleSession(sdir))
        google_all = gcal.parse_ics((sdir / "google.ics").read_bytes(), win_start, scan_end, tz)
    else:
        client = pco.PCOClient(secrets.get("PCO_APP_ID", ""), secrets.get("PCO_SECRET", ""))
        raw = secrets.get("GOOGLE_ICS_URLS", "")
        urls = [u.strip() for u in raw.replace("\n", ",").split(",") if u.strip()]
        if urls:
            progress("Reading Google Calendar\u2026")
            google_all = gcal.fetch_google(urls, win_start, scan_end, tz)
        else:
            google_all = []
            general.append(Issue("warning", "no_google", "No Google Calendar link set, so Google wasn't checked"))
    progress("Reading Planning Center Calendar\u2026")
    pco_all = pco.fetch_calendar(client, win_start, scan_end, tz, cfg.get("pco_calendar") or {})
    progress("Reading Planning Center Registrations\u2026")
    signups = pco.fetch_signups(client, win_start, win_end, tz)
    overlaps = lambda e: e.starts_at < win_end and (e.ends_at or e.starts_at) > win_start
    pco_events = [e for e in pco_all if overlaps(e) or win_start <= e.starts_at < win_end]
    google_events = inside(google_all)
    counts = {"pco": len(pco_events), "google": len(google_events), "signups": len(signups)}
    progress(f"Found {counts['pco']} PCO Calendar, {counts['google']} Google Calendar, "
             f"{counts['signups']} Registrations items")
    from collections import Counter
    flagged = Counter(e.skip_reason for e in pco_events if e.skip_reason)
    if flagged:
        progress("  Not pre-ticked: " + ", ".join(f"{n} {r[0].lower() + r[1:]}" for r, n in flagged.items()))

    vcfg = dict(cfg.get("checks") or {})
    if not google_events:
        vcfg["require_google_match"] = False
    items, g_left, s_left = match_events(pco_events, google_events, signups,
                                         threshold=float(vcfg.get("name_match_threshold", 0.6)),
                                         aliases=cfg.get("name_aliases") or {})
    for it in items:
        it.issues += verify.check_item(it, vcfg)
    cands = suggest.build_candidates(items, g_left, s_left, cfg)
    occurrences = suggest.occurrence_counts(pco_all + google_all)
    suggest.score(cands, cfg, occurrences, history)
    return Gathered((win_start, last_day), win_end, is_standard_week(cfg, win_start, win_end),
                    cands, general, counts)


def run(cfg: dict, secrets: dict, *, out_root: Path, start: str | None = None, end: str | None = None,
        dry_run: bool = False, force: bool = False, link_check: bool = True, sample: bool = False,
        extra_words: list[str] | None = None, selected: list[str] | None = None,
        use_suggestions: bool = False, history: dict[str, str] | None = None,
        asset_cache: dict[str, str] | None = None,
        progress: Callable[[str], None] = lambda msg: None) -> RunResult:
    """Builds the email.

    Which events go in:
      selected=[keys]        exactly those (from the app's checklist)
      use_suggestions=True   the suggested ones
      neither                every PCO Calendar event in range (original behaviour)
    """
    g = gather(cfg, secrets, start=start, end=end, sample=sample, history=history, progress=progress)
    (win_start, last_day), standard_week, general, counts = g.window, g.standard_week, g.general, g.counts
    if selected is not None:
        chosen = set(selected)
    elif use_suggestions:
        chosen = {c.key for c in g.candidates if c.suggested}
    else:
        only_reg = not cfg.get("include_events_without_registration", True)
        chosen = {c.key for c in g.candidates
                  if c.origin == "pco" and not c.item.primary.skip_reason
                  and not (only_reg and not c.item.registration_url)}
    picked = [c for c in g.candidates if c.key in chosen]
    left_out = [c for c in g.candidates if c.key not in chosen]
    items = [c.item for c in picked]
    for c in picked:
        reason = c.item.primary.skip_reason
        if reason:
            c.item.issues.append(Issue("error" if reason.startswith("Canceled") else "warning", "pco_flagged",
                                       f"{reason}, but included in the email", c.item.primary.name))
            if reason == "Hidden from Church Center":
                c.item.primary.public_url = ""   # its Church Center page isn't public
        if c.origin == "signup":
            c.item.issues.append(Issue("warning", "signup_only_included",
                                       "Included from Registrations, but it isn't on PCO Calendar", c.item.primary.name))
        elif c.origin == "google":
            c.item.issues.append(Issue("warning", "google_only_included",
                                       "Included from Google Calendar only; check the details", c.item.primary.name))
    if selected is None:  # the old warnings about events not in the email
        vcfg = dict(cfg.get("checks") or {})
        general += verify.check_unmatched([c.item.primary for c in left_out if c.origin == "google"],
                                          [c.item.primary for c in left_out if c.origin == "signup"], vcfg)
    if not items:
        general.append(Issue("error", "no_events", "No events selected for this date range"))
    if link_check and not sample:
        progress("Checking registration links\u2026")
        for li in verify.check_links(items):
            next(it for it in items if it.primary.name == li.event_name).issues.append(li)

    # 3. Copy + proofing
    progress("Writing and proofreading the email\u2026")
    rendered = render(items, cfg, win_start, last_day, assets=brand.local_assets(out_root))
    for pi in proof.proof_items(items, rendered.blurbs, bundled_words() + list(extra_words or [])):
        target = next((it for it in items if it.primary.name == pi.event_name), None)
        (target.issues if target else general).append(pi)
    general += proof.proof_rendered(rendered.html, rendered.plain)
    errors = [i for i in general + [x for it in items for x in it.issues] if i.severity == "error"]

    # 4. Mailchimp draft (never sends)
    campaign, blocked = None, ""
    if dry_run:
        blocked = "You chose \u201ccheck only\u201d."
    elif sample:
        blocked = "Sample mode never touches Mailchimp."
    elif errors and not force:
        blocked = f"{len(errors)} error(s) must be fixed first (or choose to create the draft anyway)."
    else:
        from .mailchimp import Mailchimp
        mc_cfg = cfg.get("mailchimp") or {}
        if not mc_cfg.get("audience_id") or not mc_cfg.get("reply_to"):
            raise ValueError("Set the Mailchimp audience ID and reply-to address in Settings")
        progress("Creating the Mailchimp draft\u2026")
        mc = Mailchimp(secrets.get("MAILCHIMP_API_KEY", ""))
        progress("Uploading church artwork to Mailchimp\u2026")
        hosted, asset_cache = brand.mailchimp_assets(mc, asset_cache or {})
        final = render(items, cfg, win_start, last_day, assets=hosted)
        campaign = mc.create_draft(
            list_id=mc_cfg["audience_id"], segment_id=mc_cfg.get("segment_id") or None,
            subject=rendered.subject, preview_text=rendered.preview_text,
            title=f"Event roundup \u2013 {range_label(win_start, last_day, short=True)}",
            from_name=mc_cfg.get("from_name") or cfg.get("church_name", ""),
            reply_to=mc_cfg["reply_to"], html=final.html, plain=final.plain)

    # 5. Outputs
    folder = f"{win_start:%Y-%m-%d}" if standard_week else f"{win_start:%Y-%m-%d} to {last_day:%Y-%m-%d}"
    out = out_root / (folder + (" (sample)" if sample else ""))
    out.mkdir(parents=True, exist_ok=True)
    (out / "email.html").write_text(rendered.html, encoding="utf-8")
    (out / "email.txt").write_text(rendered.plain, encoding="utf-8")
    (out / "report.html").write_text(build_report(items, general, rendered, (win_start, last_day),
                                                  campaign, blocked, left_out), encoding="utf-8")
    (out / "report.json").write_text(build_json(items, general, rendered, campaign), encoding="utf-8")
    return RunResult((win_start, last_day), items, general, rendered, campaign, blocked, out, counts,
                     candidates=g.candidates, left_out=left_out, asset_cache=asset_cache or {})
