"""Brand artwork for the email (from the Evanston Vineyard 2026 style guide).

Email images have to live at a public web address. When a Mailchimp draft is created,
the artwork is uploaded once to the Mailchimp account's File Manager and those addresses
are remembered. For previews and proof reports, the files are copied next to the reports.
"""
from __future__ import annotations

import base64
import hashlib
import shutil
from pathlib import Path

# Style guide palette
ROYAL_BLUE = "#2d35a2"
LIGHT_COOL_GRAY = "#e3e9e7"
BOLD_RED = "#c63030"
LAWN_GREEN = "#078e3e"
INK = "#1d1d1f"

SERIF = "'Big Caslon','Big Caslon Medium','Libre Caslon Display',Georgia,'Times New Roman',serif"
SANS = "'Neue Haas Unica Pro','Neue Haas Unica','Helvetica Neue',Helvetica,Arial,sans-serif"

FILES = {
    "icon": "icon-white.png",
    "wordmark": "wordmark-evanston-white.png",
    "footer_wordmark": "wordmark-vineyard-white.png",
    "grid": "grid-white.png",
}


def brand_dir() -> Path:
    from .pipeline import data_dir
    return data_dir() / "brand"


def local_assets(out_root: Path) -> dict[str, str]:
    """Copy artwork beside the reports; return addresses relative to a report folder."""
    dest = out_root / "_brand"
    dest.mkdir(parents=True, exist_ok=True)
    urls = {}
    for key, fname in FILES.items():
        src = brand_dir() / fname
        if src.exists():
            shutil.copyfile(src, dest / fname)
            urls[key] = f"../_brand/{fname}"
    font = data_dir_ui_font()
    if font.exists():
        shutil.copyfile(font, dest / font.name)
    return urls


def data_dir_ui_font() -> Path:
    from .pipeline import data_dir
    return data_dir() / "ui" / "fonts" / "libre-caslon-display-latin-400-normal.woff2"


def mailchimp_assets(mc, cache: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Upload any artwork Mailchimp doesn't have yet. Returns (urls, updated cache)."""
    cache = dict(cache or {})
    urls = {}
    for key, fname in FILES.items():
        data = (brand_dir() / fname).read_bytes()
        ck = f"{mc.base}:{hashlib.sha1(data).hexdigest()}"
        if ck not in cache:
            res = mc.upload_file(f"evanston-vineyard-{fname}", base64.b64encode(data).decode())
            cache[ck] = res["full_size_url"]
        urls[key] = cache[ck]
    return urls, cache
