"""End-to-end tests for `gra new dsa`, with a fake `ntn` on PATH."""

import json

import pytest
from typer.testing import CliRunner

from gra.cli import app

PAGE_URL = "https://app.notion.com/p/40ea39e73411801cab09ff4575e6709c"

PAGE = {
    "object": "page",
    "id": "40ea39e7-3411-801c-ab09-ff4575e6709c",
    "parent": {
        "type": "data_source_id",
        "data_source_id": "40ea39e7-3411-80e8-99dc-000bfafb3c60",
        "database_id": "40ea39e7-3411-808d-9d04-fff090f70993",
    },
    "properties": {
        "Name": {"type": "title", "title": [{"plain_text": "Two Sum"}]},
        "Number": {"type": "number", "number": 1},
        "Difficulty": {"type": "select", "select": {"name": "Easy"}},
        "Category": {
            "type": "multi_select",
            "multi_select": [{"name": "Array & Hashing"}],
        },
        "List": {"type": "multi_select", "multi_select": [{"name": "Blind 75"}]},
        "Link": {"type": "url", "url": "https://leetcode.com/problems/two-sum/"},
        "Status": {"type": "status", "status": {"name": "Not started"}},
    },
}


@pytest.fixture
def vault_dir(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    return root


def run(*args):
    return CliRunner().invoke(app, ["new", "dsa", *args])


def test_writes_note(fake_ntn, vault_dir):
    fake_ntn(stdout=json.dumps(PAGE))
    result = run(PAGE_URL, "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output

    lines = (vault_dir / "1. Two Sum.md").read_text().splitlines()
    assert lines[0] == "---"
    assert lines[1].startswith("created at: 20")
    assert lines[2:] == [
        "tags:",
        "  - dsa",
        "number: 1",
        "title: Two Sum",
        "difficulty: Easy",
        "category:",
        "  - Array & Hashing",
        "list:",
        "  - Blind 75",
        "notion: https://app.notion.com/p/40ea39e73411801cab09ff4575e6709c",
        "url: https://leetcode.com/problems/two-sum/",
        "---",
    ]


def test_no_number(fake_ntn, vault_dir):
    page = json.loads(json.dumps(PAGE))
    page["properties"]["Number"]["number"] = None
    fake_ntn(stdout=json.dumps(page))
    result = run(PAGE_URL, "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output
    assert "no Number" in result.output
    assert (vault_dir / "Two Sum.md").is_file()


def test_refuses_to_overwrite(fake_ntn, vault_dir):
    fake_ntn(stdout=json.dumps(PAGE))
    existing = vault_dir / "1. Two Sum.md"
    existing.write_text("mine")
    result = run(PAGE_URL, "--vault", str(vault_dir))
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert existing.read_text() == "mine"


def test_extra_tags(fake_ntn, vault_dir):
    fake_ntn(stdout=json.dumps(PAGE))
    result = run(PAGE_URL, "-t", "hash-map", "-t", "dsa", "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output
    assert "tags:\n  - dsa\n  - hash-map\nnumber:" in (vault_dir / "1. Two Sum.md").read_text()


def test_rejects_resource_page(fake_ntn, vault_dir):
    other = {
        **PAGE,
        "parent": {
            "type": "data_source_id",
            "data_source_id": "3f3a39e7-3411-8095-80f7-000b7e21a5bd",
        },
    }
    fake_ntn(stdout=json.dumps(other))
    result = run(PAGE_URL, "--vault", str(vault_dir))
    assert result.exit_code == 1
    assert "not in the DSA Problems database" in result.output


@pytest.mark.parametrize(
    "ref",
    [
        "40ea39e73411801cab09ff4575e6709c",
        "40ea39e7-3411-801c-ab09-ff4575e6709c",
        "https://www.notion.so/Two-Sum-40ea39e73411801cab09ff4575e6709c?pvs=4",
    ],
)
def test_accepts_ids_and_urls(fake_ntn, vault_dir, ref):
    fake_ntn(stdout=json.dumps(PAGE))
    result = run(ref, "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output
    assert (vault_dir / "1. Two Sum.md").is_file()
