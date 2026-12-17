"""Creates (never sends) a Mailchimp regular campaign and sets its content.

API key: Mailchimp -> Profile -> Extras -> API keys. The part after the dash is the
data center (e.g. "us21"), which is part of the API host.
"""
from __future__ import annotations

import requests


class Mailchimp:
    def __init__(self, api_key: str, session: requests.Session | None = None):
        if not api_key or "-" not in api_key:
            raise ValueError("MAILCHIMP_API_KEY must be set and look like 'xxxx-us21'")
        dc = api_key.rsplit("-", 1)[1]
        self.base = f"https://{dc}.api.mailchimp.com/3.0"
        self.s = session or requests.Session()
        self.s.auth = ("roundup", api_key)

    def _req(self, method: str, path: str, **kw) -> dict:
        r = self.s.request(method, f"{self.base}{path}", timeout=30, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail") or r.text
            except ValueError:
                detail = r.text
            raise RuntimeError(f"Mailchimp {method} {path} failed ({r.status_code}): {detail}")
        return r.json() if r.content else {}

    def ping(self) -> dict:
        return self._req("GET", "/ping")

    def upload_file(self, name: str, file_data_b64: str) -> dict:
        """Put an image in the account's File Manager so emails can show it."""
        return self._req("POST", "/file-manager/files", json={"name": name, "file_data": file_data_b64})

    def create_draft(self, *, list_id: str, subject: str, preview_text: str, title: str,
                     from_name: str, reply_to: str, html: str, plain: str,
                     segment_id: int | None = None) -> dict:
        recipients: dict = {"list_id": list_id}
        if segment_id:
            recipients["segment_opts"] = {"saved_segment_id": int(segment_id)}
        campaign = self._req("POST", "/campaigns", json={
            "type": "regular",
            "recipients": recipients,
            "settings": {
                "subject_line": subject,
                "preview_text": preview_text,
                "title": title,
                "from_name": from_name,
                "reply_to": reply_to,
                "auto_footer": False,
                "inline_css": True,
            },
            "tracking": {"opens": True, "html_clicks": True, "text_clicks": True},
        })
        self._req("PUT", f"/campaigns/{campaign['id']}/content", json={"html": html, "plain_text": plain})
        checklist = self._req("GET", f"/campaigns/{campaign['id']}/send-checklist")
        return {"id": campaign["id"], "web_id": campaign.get("web_id"),
                "archive_url": campaign.get("archive_url"), "checklist": checklist}
