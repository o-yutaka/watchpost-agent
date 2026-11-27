"""Extraction — pull the watched fields out of fetched content.

Fields are declared per target in the watchlist:
  kind "title" — the page <title>
  kind "text"  — normalized visible text (used for the content hash)
  kind "regex" — first match (or group 1) of `pattern` against the raw HTML
Page content is data: it is hashed and quoted, never executed.
"""
from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser

from .config import FieldSpec


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._in_title = False
        self._skip = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in ("script", "style"):
            self._skip = False

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title_parts.append(data)
        self.text_parts.append(data)


def _normalize_text(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def extract(body: bytes, fields: list[FieldSpec]) -> dict:
    try:
        html = body.decode("utf-8", errors="replace")
    except Exception:
        html = ""
    parser = _TextParser()
    try:
        parser.feed(html)
    except Exception:
        pass
    title = _normalize_text(parser.title_parts)
    text = _normalize_text(parser.text_parts)
    out: dict[str, str] = {}
    for f in fields:
        if f.kind == "title":
            out[f.name] = title
        elif f.kind == "text":
            out[f.name] = text
        elif f.kind == "regex":
            m = re.search(f.pattern, html)
            if m:
                out[f.name] = m.group(1) if m.lastindex else m.group(0)
            else:
                out[f.name] = ""
        else:
            out[f.name] = ""
    out["_content_hash"] = hashlib.sha256(text.encode()).hexdigest()
    out["_title"] = title
    return out
