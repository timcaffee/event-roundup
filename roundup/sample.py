"""Fake HTTP session that serves the bundled sample_data/ files, so the whole pipeline
can be tried without any accounts."""
from __future__ import annotations

import json
from pathlib import Path


class _Resp:
    def __init__(self, data: dict):
        self._data, self.status_code, self.headers, self.content = data, 200, {}, b"x"

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


class SampleSession:
    ROUTES = {"/calendar/v2/event_instances": "pco_calendar.json",
              "/registrations/v2/signups": "pco_registrations.json"}

    def __init__(self, folder: Path):
        self.folder, self.auth, self.headers = folder, None, {}

    def get(self, url, params=None, timeout=None):
        for path, fname in self.ROUTES.items():
            if url.endswith(path):
                return _Resp(json.loads((self.folder / fname).read_text(encoding="utf-8")))
        raise ValueError(f"No sample data for {url}")
