"""Problem metadata from LeetCode.

Uses LeetCode's public GraphQL endpoint, which needs no login for problem
metadata. It's unofficial and could change, so every request to it and all
reading of its responses lives in this module.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from markdownify import markdownify

ENDPOINT = "https://leetcode.com/graphql"

QUERY = """
query question($slug: String!) {
  question(titleSlug: $slug) {
    questionFrontendId
    title
    titleSlug
    difficulty
    isPaidOnly
    topicTags { name slug }
    content
  }
}
"""

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@dataclass(frozen=True)
class Tag:
    slug: str
    name: str


@dataclass(frozen=True)
class Problem:
    number: int
    slug: str
    title: str
    difficulty: str
    paid_only: bool
    tags: tuple[Tag, ...]
    # The description as LeetCode's HTML, or None when LeetCode withholds it
    # (premium problems, without a signed-in session).
    content: str | None = None

    @property
    def url(self) -> str:
        return problem_url(self.slug)


def problem_url(slug: str) -> str:
    return f"https://leetcode.com/problems/{slug}/"


_SUP_RE = re.compile(r"<sup>(.*?)</sup>", re.S)
_SUB_RE = re.compile(r"<sub>(.*?)</sub>", re.S)


def to_markdown(html: str) -> str:
    """Convert a problem description from LeetCode's HTML to Markdown.

    Superscripts and subscripts become ``^x`` and ``_x`` first, because they
    mostly sit inside ``<code>`` in constraints (``10<sup>4</sup>``), where
    Markdown can't render HTML and dropping the tag would leave ``104``.
    """
    html = _SUP_RE.sub(r"^\1", html)
    html = _SUB_RE.sub(r"_\1", html)
    # Before converting: markdownify drops a non-breaking space at the end of
    # bold text ("<strong>Follow-up:&nbsp;</strong>Can" -> "**Follow-up:**Can").
    html = html.replace("&nbsp;", " ").replace("\xa0", " ")
    text = markdownify(html, heading_style="ATX", bullets="-")
    text = "\n".join(line.rstrip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse_slug(arg: str) -> str:
    """Get the problem slug from a LeetCode problem URL or a bare slug.

    Accepts e.g. ``https://leetcode.com/problems/two-sum/``, the same with a
    trailing ``description/`` or query string, ``leetcode.com/problems/two-sum``
    and ``two-sum``. Raises ``ValueError`` otherwise.
    """
    arg = arg.strip()
    if SLUG_RE.match(arg):
        return arg

    parts = urlsplit(arg if "://" in arg else f"https://{arg}")
    host = (parts.hostname or "").lower()
    segments = [s for s in parts.path.split("/") if s]
    if (
        (host == "leetcode.com" or host.endswith(".leetcode.com"))
        and len(segments) >= 2
        and segments[0] == "problems"
        and SLUG_RE.match(segments[1])
    ):
        return segments[1]

    raise ValueError(
        f"{arg!r} is not a LeetCode problem URL or slug "
        "(expected e.g. https://leetcode.com/problems/two-sum/ or two-sum)"
    )


def _post(body: bytes) -> bytes:
    request = urllib.request.Request(
        ENDPOINT,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Referer": "https://leetcode.com",
            "User-Agent": "Mozilla/5.0 (compatible; gra)",
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


def fetch(slug: str) -> Problem:
    """Fetch a problem's metadata by slug.

    Raises ``LookupError`` if LeetCode has no such problem and
    ``RuntimeError`` if the request fails or the response isn't understood.
    """
    body = json.dumps({"query": QUERY, "variables": {"slug": slug}}).encode()
    try:
        raw = _post(body)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"LeetCode returned HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        raise RuntimeError(f"could not reach LeetCode: {reason}")

    try:
        data = json.loads(raw)
    except ValueError:
        raise RuntimeError("LeetCode did not return JSON; its API may have changed")

    question = (data.get("data") or {}).get("question") if isinstance(data, dict) else None
    if question is None:
        if isinstance(data, dict) and data.get("errors"):
            message = data["errors"][0].get("message", "unknown error")
            raise RuntimeError(f"LeetCode API error: {message}")
        raise LookupError(f"LeetCode has no problem {slug!r}")

    try:
        return Problem(
            number=int(question["questionFrontendId"]),
            slug=question["titleSlug"],
            title=question["title"],
            difficulty=question["difficulty"],
            paid_only=bool(question["isPaidOnly"]),
            tags=tuple(Tag(slug=t["slug"], name=t["name"]) for t in question["topicTags"] or []),
            content=question.get("content") or None,
        )
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("LeetCode's response was missing fields; its API may have changed")
