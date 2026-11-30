"""Line-level editing of YAML frontmatter.

A note's frontmatter is split into *blocks*: one per top-level key (the key
line plus its indented or ``- `` continuation lines), and standalone blank or
comment lines. An edit regenerates only the blocks for the keys it touches;
every other line, and the whole body, is kept byte for byte.

That split is only trusted when it agrees with a real YAML parser: each key
block is parsed on its own and the results must equal parsing the whole
frontmatter at once. Anything that doesn't fit (block scalars with blank
lines, duplicate keys, CRLF, a byte-order mark, ...) raises
:class:`FrontmatterError` rather than being guessed at.

After every edit, :func:`apply` re-parses the result and checks that the body
is unchanged and the data is exactly what the operation intended.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import yaml

from gra.vault import dump_yaml

FENCE = "---"

# A top-level key line: starts at column 0 with something that isn't
# whitespace, a comment, a list dash, a quote or flow syntax, and has a colon
# followed by whitespace or end of line. Keys may contain spaces ("created at").
_KEY_RE = re.compile(r"""^(?P<key>[^\s#\-'"\[\]{}?&*!|>%@`][^:]*?):(?:[ \t]|$)""")

# A key name gra is willing to write.
_NEW_KEY_RE = re.compile(r"""^[^\s#\-'"\[\]{}?&*!|>%@`:][^:\n]*(?<!\s)$""")


class FrontmatterError(Exception):
    """The file's frontmatter can't be edited safely line by line."""


class OpError(Exception):
    """An operation doesn't make sense for this file (e.g. a rename conflict)."""


@dataclass
class Block:
    """A run of frontmatter lines: one key's entry, or a blank/comment line."""

    lines: list[str]
    key: str | None = None
    value: Any = None

    @property
    def text(self) -> str:
        return "".join(self.lines)


@dataclass
class Document:
    """A note split into frontmatter blocks and an untouched body."""

    blocks: list[Block] = field(default_factory=list)
    body: str = ""
    closing: str = FENCE + "\n"
    # False when the file had no frontmatter and one is being created.
    had_frontmatter: bool = True

    @property
    def data(self) -> dict[str, Any]:
        return {b.key: b.value for b in self.blocks if b.key is not None}

    def index(self, key: str) -> int | None:
        for i, block in enumerate(self.blocks):
            if block.key == key:
                return i
        return None

    def render(self) -> str:
        fm = "".join(b.text for b in self.blocks)
        return f"{FENCE}\n{fm}{self.closing}{self.body}"

    def replaced(self, blocks: list[Block]) -> Document:
        return Document(blocks, self.body, self.closing, self.had_frontmatter)


def _load(text: str, what: str) -> Any:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise FrontmatterError(
            f"invalid YAML in {what}: {exc}".splitlines()[0]
        ) from exc


def parse(text: str) -> Document | None:
    """Split ``text`` into a :class:`Document`, or ``None`` if it has no frontmatter.

    Raises :class:`FrontmatterError` if it has frontmatter that can't be
    edited safely line by line.
    """
    if text.startswith("﻿"):
        raise FrontmatterError("file starts with a byte-order mark")
    if "\r" in text:
        raise FrontmatterError("file has CRLF or CR line endings")
    if not text.startswith(FENCE + "\n"):
        return None

    lines = text.splitlines(keepends=True)
    close = next(
        (i for i in range(1, len(lines)) if lines[i].rstrip("\n") == FENCE), None
    )
    if close is None:
        raise FrontmatterError("frontmatter has no closing ---")

    blocks: list[Block] = []
    current: Block | None = None
    for n, line in enumerate(lines[1:close], start=2):
        stripped = line.rstrip("\n")
        match = _KEY_RE.match(line)
        if match:
            current = Block([line], key=match.group("key").strip())
            blocks.append(current)
        elif (stripped[:1] in (" ", "\t") and stripped.strip()) or (
            stripped.startswith("- ") or stripped == "-"
        ):
            if current is None:
                raise FrontmatterError(f"line {n} continues a value with no key")
            current.lines.append(line)
        elif not stripped.strip() or stripped.lstrip().startswith("#"):
            blocks.append(Block([line]))
            current = None
        else:
            raise FrontmatterError(f"line {n} isn't a key, list item or comment")

    whole = _load("".join(lines[1:close]), "frontmatter")
    if whole is None:
        whole = {}
    if not isinstance(whole, dict):
        raise FrontmatterError("frontmatter isn't a mapping of keys to values")

    seen: dict[str, Any] = {}
    for block in blocks:
        if block.key is None:
            continue
        parsed = _load(block.text, f"key {block.key!r}")
        if not isinstance(parsed, dict) or list(parsed) != [block.key]:
            raise FrontmatterError(f"can't isolate key {block.key!r} line by line")
        if block.key in seen:
            raise FrontmatterError(f"duplicate key {block.key!r}")
        block.value = parsed[block.key]
        seen[block.key] = block.value

    if seen != whole:
        raise FrontmatterError("line-by-line reading disagrees with the YAML parser")

    return Document(blocks, "".join(lines[close + 1 :]), lines[close])


def new_document(text: str) -> Document:
    """An empty frontmatter in front of ``text``, for a file that has none."""
    return Document([], text, FENCE + "\n", had_frontmatter=False)


# --- values -----------------------------------------------------------------


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def as_list(value: Any) -> list[Any]:
    """A value as a list of items: empty -> [], scalar -> [scalar]."""
    if is_empty(value):
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def _dedupe(items: list[Any]) -> list[Any]:
    seen: set[str] = set()
    out = []
    for item in items:
        if str(item) not in seen:
            seen.add(str(item))
            out.append(item)
    return out


def matches(value: Any, wanted: str) -> bool:
    """Whether ``value`` is ``wanted`` or is a list containing it."""
    return any(str(item) == wanted for item in as_list(value))


def check_key(key: str) -> str:
    if not _NEW_KEY_RE.match(key):
        raise ValueError(f"{key!r} isn't a key gra will write")
    return key


def check_value(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("values can't contain newlines")
    return value


def entry(key: str, value: Any) -> Block:
    """A freshly rendered block for ``key: value``."""
    text = dump_yaml({key: value})
    return Block(text.splitlines(keepends=True), key=key, value=value)


# --- operations ---------------------------------------------------------------
#
# Each operation takes a Document and returns (new document, expected data).
# Returning the same document object means "nothing to change".

Op = Callable[[Document], tuple[Document, dict[str, Any]]]


def _without(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k not in keys}


def _put(doc: Document, key: str, value: Any) -> tuple[Document, dict[str, Any]]:
    """Set ``key`` to ``value``, in place if present, else at the end."""
    blocks = list(doc.blocks)
    i = doc.index(key)
    if i is None:
        blocks.append(entry(key, value))
    else:
        if doc.blocks[i].value == value and type(doc.blocks[i].value) is type(value):
            return doc, doc.data
        blocks[i] = entry(key, value)
    return doc.replaced(blocks), {**doc.data, key: value}


def _drop_key(doc: Document, key: str) -> tuple[Document, dict[str, Any]]:
    i = doc.index(key)
    if i is None:
        return doc, doc.data
    blocks = doc.blocks[:i] + doc.blocks[i + 1 :]
    return doc.replaced(blocks), _without(doc.data, key)


def set_(key: str, value: str | list[str]) -> Op:
    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        return _put(doc, key, value)

    return op


def remove(key: str, *, if_empty: bool = False) -> Op:
    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        i = doc.index(key)
        if i is None or (if_empty and not is_empty(doc.blocks[i].value)):
            return doc, doc.data
        return _drop_key(doc, key)

    return op


def rename(old: str, new: str) -> Op:
    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        i = doc.index(old)
        if i is None or old == new:
            return doc, doc.data
        if doc.index(new) is not None:
            raise OpError(f"already has a {new!r} key")
        block = doc.blocks[i]
        first = block.lines[0]
        raw_key = _KEY_RE.match(first).group("key")
        # Only the key text changes; the rest of the line and the value's
        # lines are kept as written.
        renamed = Block(
            [new + first[len(raw_key) :], *block.lines[1:]], new, block.value
        )
        blocks = list(doc.blocks)
        blocks[i] = renamed
        expected = {(new if k == old else k): v for k, v in doc.data.items()}
        return doc.replaced(blocks), expected

    return op


def add(key: str, values: list[str]) -> Op:
    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        i = doc.index(key)
        current = None if i is None else doc.blocks[i].value
        if not is_empty(current) and not isinstance(current, list):
            raise OpError(f"{key!r} is a single value, not a list")
        items = as_list(current)
        merged = _dedupe(items + values)
        if i is not None and merged == items:
            return doc, doc.data
        return _put(doc, key, merged)

    return op


def drop(key: str, values: list[str]) -> Op:
    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        i = doc.index(key)
        if i is None:
            return doc, doc.data
        items = as_list(doc.blocks[i].value)
        kept = [item for item in items if str(item) not in values]
        if kept == items:
            return doc, doc.data
        if not kept:
            return _drop_key(doc, key)
        return _put(doc, key, kept)

    return op


def replace(key: str, old: str, new: str) -> Op:
    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        i = doc.index(key)
        if i is None:
            return doc, doc.data
        value = doc.blocks[i].value
        if isinstance(value, list):
            if not any(str(item) == old for item in value):
                return doc, doc.data
            return _put(doc, key, _dedupe([new if str(v) == old else v for v in value]))
        if value is not None and str(value) == old:
            return _put(doc, key, new)
        return doc, doc.data

    return op


def move(src: str, dest: str) -> Op:
    """Move ``src``'s values into list ``dest`` and remove ``src``.

    If ``dest`` doesn't exist it takes ``src``'s place in the frontmatter. An
    empty ``src`` is simply removed.
    """

    def op(doc: Document) -> tuple[Document, dict[str, Any]]:
        i = doc.index(src)
        if i is None or src == dest:
            return doc, doc.data
        j = doc.index(dest)
        current = None if j is None else doc.blocks[j].value
        if not is_empty(current) and not isinstance(current, list):
            raise OpError(f"{dest!r} is a single value, not a list")
        moving = as_list(doc.blocks[i].value)
        merged = _dedupe(as_list(current) + moving)

        if not moving:
            return _drop_key(doc, src)

        blocks = list(doc.blocks)
        if j is None:
            blocks[i] = entry(dest, merged)
            expected = {}
            for k, v in doc.data.items():
                if k == src:
                    expected[dest] = merged
                else:
                    expected[k] = v
            return doc.replaced(blocks), expected

        blocks[j] = entry(dest, merged)
        del blocks[i]
        expected = {**_without(doc.data, src), dest: merged}
        return doc.replaced(blocks), expected

    return op


# --- applying -----------------------------------------------------------------


@dataclass
class Edit:
    """The outcome of running an operation on one file's text."""

    old: str
    new: str
    document: Document

    @property
    def changed(self) -> bool:
        return self.old != self.new


def apply(text: str, op: Op, *, create: bool = False) -> Edit | None:
    """Run ``op`` on ``text`` and verify the result.

    Returns ``None`` if the file has no frontmatter (and ``create`` is false).
    Raises :class:`FrontmatterError` or :class:`OpError` for files that can't
    or shouldn't be edited, and ``AssertionError`` if verification fails
    (a bug in gra, never written to disk).
    """
    doc = parse(text)
    if doc is None:
        if not create:
            return None
        doc = new_document(text)

    new_doc, expected = op(doc)
    if new_doc is doc:
        return Edit(text, text, doc)
    if not new_doc.blocks and not doc.had_frontmatter:
        return Edit(text, text, doc)

    if doc.had_frontmatter and all(b.key is None for b in new_doc.blocks):
        # Every key is gone: drop the fences too, rather than leave an empty
        # "---\n---" block. Not possible if the body itself starts with a
        # fence, since it would then be read as frontmatter.
        if not doc.body.startswith(FENCE + "\n"):
            assert not expected, f"removed every key but expected {expected!r}"
            return Edit(text, doc.body, new_document(doc.body))

    new_text = new_doc.render()
    check = parse(new_text)
    assert check is not None, "edited file lost its frontmatter"
    assert check.body == doc.body, "edit changed the body"
    assert new_text.endswith(doc.body), "edit changed the body"
    assert check.data == expected, (
        f"edit produced {check.data!r}, expected {expected!r}"
    )
    return Edit(text, new_text, check)
