"""Tests for line-level frontmatter parsing and editing."""

from datetime import datetime

import pytest

from gra import frontmatter as fm

NOTE = """---
created at: 2026-09-08T16:14:00
type:
module:\x20
# a comment that must survive
aliases: [hash table]
domain:
  - cuda
  - cpp
title: 'quoted: value'
---
Body text.
---
A horizontal rule above, and [[links]].
"""


def edit(text, op, **kw):
    result = fm.apply(text, op, **kw)
    assert result is not None
    return result.new


# --- parsing ------------------------------------------------------------------


def test_no_frontmatter_is_none():
    assert fm.parse("Just a body.\n") is None
    assert fm.parse("") is None


def test_parse_keys_values_and_body():
    doc = fm.parse(NOTE)
    assert list(doc.data) == [
        "created at",
        "type",
        "module",
        "aliases",
        "domain",
        "title",
    ]
    assert doc.data["created at"] == datetime(2026, 9, 8, 16, 14)
    assert doc.data["domain"] == ["cuda", "cpp"]
    assert doc.body == "Body text.\n---\nA horizontal rule above, and [[links]].\n"


@pytest.mark.parametrize(
    "text",
    [
        NOTE,
        "---\n---\nbody\n",
        "---\nkey: value\n---",
        "---\naliases:\n- unindented list\n---\n",
        "---\n\nspaced: true\n\n---\nbody",
        "---\ndesc: |\n  line one\n  line two\n---\n",
    ],
)
def test_render_round_trips_exactly(text):
    assert fm.parse(text).render() == text


@pytest.mark.parametrize(
    "text, message",
    [
        ("﻿---\na: 1\n---\n", "byte-order mark"),
        ("---\r\na: 1\r\n---\r\n", "CRLF"),
        ("---\na: 1\n", "no closing"),
        ("---\na: [1\n---\n", "invalid YAML"),
        ("---\na: 1\na: 2\n---\n", "duplicate"),
        ("---\n  - orphan\n---\n", "no key"),
        ("---\ndesc: |\n  one\n\n  two\n---\n", "no key"),
        ("---\n- a\n- b\n---\n", "no key"),
        ('---\n"quoted key": 1\n---\n', "isn't a key"),
    ],
)
def test_unsafe_frontmatter_is_refused(text, message):
    with pytest.raises(fm.FrontmatterError, match=message):
        fm.parse(text)


# --- operations -----------------------------------------------------------------


def test_rename_changes_only_the_key():
    new = edit(NOTE, fm.rename("domain", "tags"))
    assert new == NOTE.replace("\ndomain:\n", "\ntags:\n")


def test_rename_keeps_odd_value_formatting():
    text = "---\nmodule: \n---\n"
    assert edit(text, fm.rename("module", "course")) == "---\ncourse: \n---\n"


def test_rename_conflict_is_an_error():
    with pytest.raises(fm.OpError, match="already has"):
        fm.apply(NOTE, fm.rename("type", "domain"))


def test_rename_missing_key_is_unchanged():
    assert not fm.apply(NOTE, fm.rename("nope", "other")).changed


def test_remove_key():
    new = edit(NOTE, fm.remove("domain"))
    assert "domain" not in new and "  - cuda" not in new
    assert new == NOTE.replace("domain:\n  - cuda\n  - cpp\n", "")


def test_remove_if_empty():
    assert not fm.apply(NOTE, fm.remove("domain", if_empty=True)).changed
    new = edit(NOTE, fm.remove("module", if_empty=True))
    assert new == NOTE.replace("module: \n", "")


def test_removing_last_key_drops_fences():
    assert edit("---\ntags:\n  - x\n---\nBody\n", fm.remove("tags")) == "Body\n"


def test_removing_last_key_keeps_fences_if_body_starts_with_one():
    text = "---\ntags: x\n---\n---\nnot frontmatter\n"
    assert edit(text, fm.remove("tags")) == "---\n---\n---\nnot frontmatter\n"


def test_set_existing_and_new_key():
    new = edit(NOTE, fm.set_("type", "topic"))
    assert new == NOTE.replace("type:\n", "type: topic\n")
    new = edit(NOTE, fm.set_("status", ["a", "b"]))
    assert new.endswith(
        "title: 'quoted: value'\nstatus:\n  - a\n  - b\n---\n" + fm.parse(NOTE).body
    )


def test_set_same_value_is_unchanged():
    assert not fm.apply("---\na: x\n---\n", fm.set_("a", "x")).changed


def test_set_create_adds_frontmatter():
    assert edit("Body\n", fm.set_("a", "x"), create=True) == "---\na: x\n---\nBody\n"
    assert fm.apply("Body\n", fm.set_("a", "x")) is None


def test_add_to_list_dedupes():
    new = edit(NOTE, fm.add("domain", ["cpp", "python"]))
    assert "domain:\n  - cuda\n  - cpp\n  - python\n" in new


def test_add_to_empty_and_missing():
    assert "type:\n  - x\n" in edit(NOTE, fm.add("type", ["x"]))
    assert "new:\n  - x\n" in edit(NOTE, fm.add("new", ["x"]))


def test_add_to_scalar_is_an_error():
    with pytest.raises(fm.OpError, match="single value"):
        fm.apply(NOTE, fm.add("title", ["x"]))


def test_drop_items_and_empty_list_removes_key():
    assert "domain:\n  - cuda\n" in edit(NOTE, fm.drop("domain", ["cpp"]))
    assert "domain" not in edit(NOTE, fm.drop("domain", ["cpp", "cuda"]))


def test_replace_in_list_dedupes_and_scalar():
    assert "domain:\n  - cuda\n" in edit(NOTE, fm.replace("domain", "cpp", "cuda"))
    assert "type: x" not in edit(NOTE, fm.replace("type", "x", "y"))
    text = "---\nresource: article\n---\n"
    assert (
        edit(text, fm.replace("resource", "article", "blog"))
        == "---\nresource: blog\n---\n"
    )


def test_move_into_missing_dest_takes_src_place():
    new = edit(NOTE, fm.move("domain", "tags"))
    assert new == NOTE.replace("\ndomain:\n", "\ntags:\n")


def test_move_scalar_src_becomes_list():
    text = "---\ndomain: cuda\nb: 1\n---\n"
    assert edit(text, fm.move("domain", "tags")) == "---\ntags:\n  - cuda\nb: 1\n---\n"


def test_move_merges_into_existing_dest():
    text = "---\ntags:\n  - a\ndomain:\n  - a\n  - b\n---\n"
    assert edit(text, fm.move("domain", "tags")) == "---\ntags:\n  - a\n  - b\n---\n"


def test_move_empty_src_is_removed():
    text = "---\ncreated at: 2026-01-01T00:00:00\ndomain: \n---\nBody\n"
    assert (
        edit(text, fm.move("domain", "tags"))
        == "---\ncreated at: 2026-01-01T00:00:00\n---\nBody\n"
    )


def test_move_into_scalar_dest_is_an_error():
    with pytest.raises(fm.OpError, match="single value"):
        fm.apply("---\ntags: x\ndomain: [a]\n---\n", fm.move("domain", "tags"))


def test_body_is_never_touched():
    body = fm.parse(NOTE).body
    for op in [
        fm.rename("domain", "tags"),
        fm.remove("title"),
        fm.add("domain", ["x"]),
        fm.move("domain", "tags"),
        fm.set_("type", "y"),
    ]:
        assert edit(NOTE, op).endswith("---\n" + body)


def test_check_key_and_value():
    assert fm.check_key("created at") == "created at"
    for bad in ["", "a: b", "-x", "#x", " x", "x "]:
        with pytest.raises(ValueError):
            fm.check_key(bad)
    with pytest.raises(ValueError):
        fm.check_value("a\nb")
