"""Vault helpers shared across gra templates.

Everything that is about the vault rather than any one kind of page lives
here: building ``created at``, rendering YAML frontmatter the way Obsidian and
the rest of the vault write it, and writing a new page without clobbering an
existing one.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

# Default vault location; overridable with --vault or GRA_VAULT.
DEFAULT_VAULT = Path.home() / "main-vault"


class _VaultDumper(yaml.SafeDumper):
    """SafeDumper tuned to match the vault's hand-written frontmatter.

    - list items are indented under their key (``  - cuda``), as Obsidian
      writes them;
    - ``None`` renders as an empty value (``domain:``) rather than ``null``;
    - datetimes render as unquoted ``YYYY-MM-DDTHH:mm:ss``, which Obsidian
      reads as a Date & time property.
    """

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        return super().increase_indent(flow, False)


_VaultDumper.add_representer(
    type(None),
    lambda dumper, _: dumper.represent_scalar("tag:yaml.org,2002:null", ""),
)
_VaultDumper.add_representer(
    datetime,
    lambda dumper, value: dumper.represent_scalar(
        "tag:yaml.org,2002:timestamp", value.strftime("%Y-%m-%dT%H:%M:%S")
    ),
)


def now() -> datetime:
    """The current local time, to the second, for ``created at``."""
    return datetime.now().replace(microsecond=0)


def to_local(timestamp: str) -> datetime:
    """Convert an ISO 8601 UTC timestamp (e.g. GitHub's ``...Z``) to naive local time.

    The vault stores datetimes without a timezone, in local time, so this
    keeps external timestamps comparable with ``created at``.
    """
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    return parsed.astimezone().replace(tzinfo=None)


def dump_yaml(mapping: dict[str, Any]) -> str:
    """Render ``mapping`` as YAML the way the vault writes frontmatter."""
    return yaml.dump(
        mapping,
        Dumper=_VaultDumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=10_000,
    )


def render(frontmatter: dict[str, Any], body: str = "") -> str:
    """Render a page: ``---``-fenced YAML frontmatter followed by ``body``."""
    return f"---\n{dump_yaml(frontmatter)}---\n{body}"


# Obsidian tag syntax: letters, digits, _, - and / for nesting (no empty
# segments), and at least one character that isn't a digit.
TAG_RE = re.compile(r"^(?!/)(?!.*//)(?!.*/$)[\w/-]*[^\W\d][\w/-]*$")


def check_tag(tag: str) -> str:
    """Return ``tag`` if it's one gra will write on a new note, else raise ``ValueError``.

    Beyond Obsidian's syntax, the vault's convention is lowercase only:
    Bases groups tags case-sensitively, so ``DSA`` and ``dsa`` would split.
    """
    if not TAG_RE.match(tag):
        raise ValueError(
            f"{tag!r} isn't a valid tag (letters, digits, _ - and /, not all digits)"
        )
    if tag != tag.lower():
        raise ValueError(f"{tag!r} should be lowercase ({tag.lower()!r})")
    return tag


# Characters that can't go in a page's file name: illegal on some OS
# (/ \ : * ? " < > |) or meaningful in Obsidian links (# ^ [ ]).
_UNSAFE_FILENAME_RE = re.compile(r'[/\\:*?"<>|#^\[\]]')


def safe_filename(title: str) -> str:
    """Turn a page title into a file name stem (no ``.md``).

    Removes characters that are illegal in file names or break Obsidian
    links, keeps spaces (the vault uses spaced titles), collapses runs of
    whitespace and drops leading dots so the page isn't hidden. Raises
    ``ValueError`` if nothing is left.
    """
    name = _UNSAFE_FILENAME_RE.sub("", title)
    name = " ".join(name.split()).lstrip(".").strip()
    if not name:
        raise ValueError(f"title {title!r} leaves no usable file name")
    return name


def check_writable(path: Path) -> None:
    """Check that a new page can be written at ``path``.

    Raises ``FileExistsError`` if ``path`` exists and ``FileNotFoundError`` if
    its directory doesn't (directories in the vault are created by hand).
    """
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    if not path.parent.is_dir():
        raise FileNotFoundError(f"{path.parent} does not exist")


def write_page(path: Path, content: str) -> None:
    """Write a new page, refusing to overwrite an existing one."""
    check_writable(path)
    path.write_text(content, encoding="utf-8")
