"""Voice memos Worker access helpers for gra.

Talks to the voice-memos Cloudflare Worker (``~/Projects/voice-memos-worker``),
which stores memos shared from Voice Memos in R2 and transcribes them. Every
request needs the Worker's ``API_TOKEN`` as a bearer token.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

DEFAULT_URL = "https://memos.conormcleod.com"

# Voice Memos' own name for a recording, e.g. "New Recording 145". Not worth
# keeping as a title.
DEFAULT_TITLE_RE = re.compile(r"^New Recording( \d+)?$")


class Client:
    """A minimal client for the Worker's JSON/text API."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _get(self, path: str) -> bytes:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            headers={
                "Authorization": f"Bearer {self.token}",
                # Cloudflare refuses urllib's default user agent (error 1010)
                "User-Agent": "gra",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace").strip()
            raise RuntimeError(f"GET {path} failed ({exc.code}): {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"could not reach {self.base_url}: {exc.reason}") from exc

    def memos(self) -> Iterator[dict[str, Any]]:
        """Every stored memo, following the listing's paging cursor."""
        cursor = None
        while True:
            query = f"?cursor={urllib.parse.quote(cursor)}" if cursor else ""
            page = json.loads(self._get(f"/memos{query}"))
            yield from page["memos"]
            cursor = page.get("cursor")
            if not cursor:
                return

    def transcript(self, key: str) -> str:
        """The cleaned transcript of memo ``key``."""
        return self._get(f"/memos/{urllib.parse.quote(key)}/transcript").decode("utf-8")


def is_default_title(title: str | None) -> bool:
    """Whether ``title`` is missing or one Voice Memos made up."""
    return not title or bool(DEFAULT_TITLE_RE.match(title))
