"""Command line entry point (the desktop app is roundup/app.py).

    python -m roundup                     # next week's roundup -> checks -> Mailchimp draft
    python -m roundup --dry-run           # everything except creating the Mailchimp draft
    python -m roundup --start 2027-01-03  # pick the first day (runs the usual number of days)
    python -m roundup --start 2027-01-03 --end 2027-01-31   # any range you like
    python -m roundup --days 14           # next two weeks from the usual start day
    python -m roundup --suggest           # list suggested events and why, then stop
    python -m roundup --suggested         # build the email from the suggested events only
    python -m roundup --sample --dry-run  # try it with the bundled sample data, no accounts needed
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import webbrowser
from pathlib import Path

import yaml

from .pipeline import default_config, run

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> None:
    """Minimal .env reader (KEY=value lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="roundup", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--start", help="First day to include, YYYY-MM-DD")
    ap.add_argument("--end", help="Last day to include, YYYY-MM-DD")
    ap.add_argument("--days", type=int, help="Number of days to include (instead of --end)")
    ap.add_argument("--dry-run", action="store_true", help="Don't create the Mailchimp draft")
    ap.add_argument("--force", action="store_true", help="Create the draft even if errors were found")
    ap.add_argument("--suggest", action="store_true", help="List every event with a suggestion, then stop")
    ap.add_argument("--suggested", action="store_true",
                    help="Include only the suggested events (default: every PCO Calendar event)")
    ap.add_argument("--no-link-check", action="store_true", help="Skip loading each registration link")
    ap.add_argument("--sample", action="store_true", help="Use bundled sample data instead of the real apps")
    ap.add_argument("--open", action="store_true", help="Open the proof report when done")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")

    load_env(ROOT / ".env")
    cfg_path = Path(args.config)
    if cfg_path.exists():
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    else:
        print("config.yaml not found; using the defaults")
        cfg = default_config()
    if args.days and args.end:
        ap.error("use --end or --days, not both")
    if args.days:
        if args.days < 1:
            ap.error("--days must be 1 or more")
        cfg["days_ahead"] = args.days
    words_file = ROOT / "custom_words.txt"
    extra = words_file.read_text(encoding="utf-8").splitlines() if words_file.exists() else []

    if args.suggest:
        from .pipeline import gather
        try:
            g = gather(cfg, dict(os.environ), start=args.start, end=args.end, sample=args.sample, progress=print)
        except ValueError as exc:
            ap.error(str(exc))
        print()
        for c in g.candidates:
            p = c.item.primary
            mark = "[x]" if c.suggested else "[ ]"
            print(f"{mark} {p.starts_at:%a %b %d %I:%M %p}  {p.name}  ({c.origin}, score {c.score})")
            for sign, text in c.reasons:
                print(f"        {sign} {text}")
        return 0

    cache_file = ROOT / "output" / ".mailchimp_assets.json"
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    except ValueError:
        cache = {}
    try:
        res = run(cfg, dict(os.environ), out_root=ROOT / "output", start=args.start, end=args.end,
                  dry_run=args.dry_run, force=args.force, link_check=not args.no_link_check,
                  sample=args.sample, extra_words=extra, use_suggestions=args.suggested,
                  asset_cache=cache, progress=print)
    except ValueError as exc:
        ap.error(str(exc))

    if res.asset_cache != cache:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(res.asset_cache, indent=2), encoding="utf-8")

    print(f"\nSubject: {res.rendered.subject}")
    print(f"{len(res.items)} events | {len(res.errors)} errors | {len(res.warnings)} warnings")
    for i in res.errors + res.warnings:
        print("  " + str(i))
    print("\nMailchimp: " + (f"draft {res.campaign['id']} created (not sent)" if res.campaign
                             else "no draft. " + res.blocked))
    print(f"Proof report: {res.report_path}")
    if args.open:
        webbrowser.open(res.report_path.as_uri())
    return 1 if res.errors else 0
