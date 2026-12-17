"""Proof report: one page a staff member reads before sending the Mailchimp draft."""
from __future__ import annotations

import html as h
import json
from datetime import datetime

from .textutil import fmt
from .models import Issue, RoundupItem
from .render import Rendered, when_line


DASH = "\u2014"


def _t(dt: datetime | None, all_day: bool = False) -> str:
    if dt is None:
        return "\u2014"
    return fmt(dt, "%a %b %-d") + ("" if all_day else fmt(dt, ", %-I:%M %p"))


def _badge(issues: list[Issue]) -> str:
    if any(i.severity == "error" for i in issues):
        return '<span class="b err">Fix</span>'
    if issues:
        return '<span class="b warn">Check</span>'
    return '<span class="b ok">OK</span>'


def build_report(items: list[RoundupItem], general: list[Issue], rendered: Rendered,
                 window: tuple[datetime, datetime], campaign: dict | None, blocked_reason: str,
                 left_out: list | None = None) -> str:
    all_issues = general + [i for it in items for i in it.issues]
    n_err = sum(i.severity == "error" for i in all_issues)
    n_warn = sum(i.severity == "warning" for i in all_issues)

    rows = []
    for it in items:
        p, g, s = it.primary, it.google, it.signup
        link = it.registration_url
        issues_html = "".join(f'<li class="{i.severity}">{h.escape(i.message)}</li>' for i in it.issues)
        rows.append(f"""
<tr><td>{_badge(it.issues)}</td>
<td><b>{h.escape(p.name)}</b><br><small>{h.escape(when_line(it))}</small></td>
<td>{_t(p.starts_at, p.all_day)}<br><small>{h.escape(p.location or '')}</small></td>
<td>{_t(g.starts_at, g.all_day) if g else '<i>not found</i>'}<br><small>{h.escape(g.location) if g else ''}</small></td>
<td>{_t(s.starts_at, s.all_day) if s else ('<i>not found</i>' if p.registration_url else '<i>no signup</i>')}<br><small>{h.escape(s.location) if s else ''}</small></td>
<td>{f'<a href="{h.escape(link)}">link</a>' if link else DASH}</td>
<td><ul>{issues_html}</ul></td></tr>""")

    general_html = "".join(
        f'<li class="{i.severity}">{h.escape(str(i))}</li>' for i in general) or "<li>None</li>"

    origin_label = {"pco": "PCO Calendar", "signup": "Registrations only", "google": "Google Calendar only"}
    left_rows = "".join(
        f"<li><b>{h.escape(c.item.primary.name)}</b> <small>({h.escape(when_line(c.item))}, "
        f"{origin_label.get(c.origin, c.origin)})</small>"
        + (f" \u2014 <small>{h.escape('; '.join(t for _, t in c.reasons))}</small>" if c.reasons else "")
        + "</li>" for c in (left_out or []))
    left_html = (f"<h2>Not included</h2><ul>{left_rows}</ul>" if left_rows else "")

    if campaign:
        ready = campaign.get("checklist", {}).get("is_ready")
        cl_items = "".join(f"<li>{h.escape(c.get('heading', ''))}: {h.escape(c.get('details', ''))}</li>"
                           for c in campaign.get("checklist", {}).get("items", []) if c.get("type") != "success")
        mc = (f"<p>Draft campaign created (id <code>{h.escape(campaign['id'])}</code>). "
              f"Mailchimp send checklist: <b>{'ready' if ready else 'not ready'}</b>.</p>"
              f"{'<ul>' + cl_items + '</ul>' if cl_items else ''}"
              "<p>Nothing has been sent. Review it in Mailchimp \u2192 Campaigns.</p>")
    else:
        mc = f"<p><b>No Mailchimp draft was created.</b> {h.escape(blocked_reason)}</p>"

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Roundup proof report</title>
<style>
@font-face{{font-family:"Libre Caslon Display";src:url("../_brand/libre-caslon-display-latin-400-normal.woff2") format("woff2")}}
:root{{--blue:#2d35a2;--gray:#e3e9e7;--red:#c63030;--green:#078e3e;--ink:#1d1d1f;
  --serif:"Big Caslon","Big Caslon Medium","Libre Caslon Display",Georgia,serif;
  --sans:"Neue Haas Unica Pro","Neue Haas Unica","Helvetica Neue",Helvetica,Arial,sans-serif}}
body{{font-family:var(--sans);margin:0;color:var(--ink);background:#fff;border-top:12px solid var(--blue)}}
.wrap{{max-width:1200px;margin:0 auto;padding:22px 40px 50px}}
.label{{font-style:italic;font-size:15px;margin:0 0 26px}}
h1{{font-family:var(--serif);font-weight:400;font-size:44px;line-height:1;text-transform:uppercase;color:var(--blue);margin:0 0 10px;letter-spacing:-.3px}}
h2{{font-family:var(--serif);font-weight:400;font-size:26px;text-transform:uppercase;color:var(--blue);margin:38px 0 12px;padding-top:10px;border-top:1px solid var(--ink)}}
table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border-bottom:1px solid #d5dbd9;padding:9px 8px;vertical-align:top;text-align:left}}
th{{font-weight:400;font-style:italic;border-bottom:1px solid var(--ink)}}small{{color:#5d6166}}ul{{margin:0;padding-left:18px}}
li.error{{color:var(--red)}}li.warning{{color:var(--blue)}}
.b{{display:inline-block;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.6px}}
.ok{{background:#e0f1e7;color:var(--green)}}.warn{{background:#e6e8f6;color:var(--blue)}}.err{{background:#f7e3e3;color:var(--red)}}
.sum{{display:flex;gap:12px;margin:18px 0 6px}}.sum div{{background:var(--gray);padding:10px 18px;border-radius:2px;font-size:12px;text-transform:uppercase;letter-spacing:1px;font-weight:600}}
.sum b{{display:block;font-family:var(--serif);font-weight:400;font-size:34px;letter-spacing:0}}
a{{color:var(--blue)}}
iframe{{width:100%;height:900px;border:0;background:var(--gray)}}
.foot{{display:flex;justify-content:space-between;margin-top:40px;font-size:14px}}
</style></head><body><div class="wrap">
<p class="label">Event Roundup, Proof report</p>
<h1>Proof report</h1>
<p>Events from {fmt(window[0], '%a %b %-d')} to {fmt(window[1], '%a %b %-d, %Y')}. Generated {fmt(datetime.now(), '%b %-d, %Y %-I:%M %p')}.</p>
<div class="sum"><div><b>{len(items)}</b>events</div><div><b>{n_err}</b>errors</div><div><b>{n_warn}</b>warnings</div></div>
<h2>Mailchimp</h2>{mc}
<p><b>Subject:</b> {h.escape(rendered.subject)}<br><b>Preview text:</b> {h.escape(rendered.preview_text)}</p>
<h2>Events checked across apps</h2>
<table><tr><th></th><th>Event (as emailed)</th><th>PCO Calendar</th><th>Google Calendar</th><th>Registrations</th><th>Link</th><th>Issues</th></tr>
{''.join(rows)}</table>
<h2>Other findings</h2><ul>{general_html}</ul>
{left_html}
<h2>Email preview</h2>
<iframe srcdoc="{h.escape(rendered.html)}"></iframe>
<div class="foot"><span>Vineyard Christian Church of Evanston</span><span>Event Roundup</span></div>
</div></body></html>"""


def build_json(items: list[RoundupItem], general: list[Issue], rendered: Rendered, campaign: dict | None) -> str:
    def ev(e):
        return None if e is None else {"name": e.name, "starts_at": e.starts_at.isoformat(),
                                       "location": e.location, "registration_url": e.registration_url}
    return json.dumps({
        "subject": rendered.subject, "preview_text": rendered.preview_text,
        "campaign": {k: v for k, v in (campaign or {}).items() if k != "checklist"} or None,
        "events": [{"pco": ev(i.primary), "google": ev(i.google), "signup": ev(i.signup),
                    "registration_url": i.registration_url,
                    "issues": [vars(x) for x in i.issues]} for i in items],
        "other_issues": [vars(x) for x in general],
    }, indent=2)
