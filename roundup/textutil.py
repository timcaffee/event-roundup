"""Small text helpers shared by sources, proofing and rendering."""
from __future__ import annotations

import html
import re
import unicodedata

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(p|div|br|li|h[1-6]|tr)[^>]*>", re.I)


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = _BLOCK.sub("\n", value)
    text = _TAG.sub("", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()


STOPWORDS = {"the", "a", "an", "and", "of", "for", "at", "to", "in", "on", "with", "our", "&"}


def normalize_name(name: str) -> str:
    """Lowercase, strip accents/punctuation/stopwords so 'The Men's Breakfast!' ~ 'mens breakfast'."""
    name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    name = name.lower().replace("'", "").replace("\u2019", "")
    name = re.sub(r"(?<=[a-z])-(?=[a-z])", "", name)  # kick-off -> kickoff
    words = re.findall(r"[a-z0-9]+", name)
    return " ".join(w for w in words if w not in STOPWORDS)


def truncate(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "\u2026"


_UNPADDED = re.compile(r"%-([a-zA-Z])")


def fmt(dt, pattern: str) -> str:
    """strftime that understands %-d / %-I (no leading zero) on every OS, including Windows."""
    pattern = _UNPADDED.sub(lambda m: str(int(dt.strftime("%" + m.group(1)))).replace("%", "%%"), pattern)
    return dt.strftime(pattern)
