"""End-to-end tests for `gra new dsa`, with LeetCode's API faked."""

import json

import pytest
from typer.testing import CliRunner

from gra import leetcode
from gra.cli import app

PROBLEMS = "DSA Problems"

QUESTIONS = {
    "two-sum": {
        "questionFrontendId": "1",
        "title": "Two Sum",
        "titleSlug": "two-sum",
        "difficulty": "Easy",
        "isPaidOnly": False,
        "topicTags": [{"name": "Array", "slug": "array"}, {"name": "Hash Table", "slug": "hash-table"}],
        "content": "<p>Given <code>nums</code>&nbsp;and <code>target</code>.</p>\n\n<p>&nbsp;</p>\n"
        "<pre>\n<strong>Input:</strong> nums = [2,7]\n</pre>\n\n<ul>\n\t<li><code>2 &lt;= n &lt;= 10<sup>4</sup></code></li>\n</ul>",
    },
    "meeting-rooms": {
        "questionFrontendId": "252",
        "title": "Meeting Rooms",
        "titleSlug": "meeting-rooms",
        "difficulty": "Easy",
        "isPaidOnly": True,
        "topicTags": [],
    },
}


@pytest.fixture(autouse=True)
def fake_leetcode(monkeypatch):
    def post(body: bytes) -> bytes:
        slug = json.loads(body)["variables"]["slug"]
        return json.dumps({"data": {"question": QUESTIONS.get(slug)}}).encode()

    monkeypatch.setattr(leetcode, "_post", post)


@pytest.fixture
def vault_dir(tmp_path):
    root = tmp_path / "vault"
    (root / PROBLEMS).mkdir(parents=True)
    return root


def run(*args):
    return CliRunner().invoke(app, ["new", "dsa", *args])


def test_writes_note(vault_dir):
    result = run("https://leetcode.com/problems/two-sum/", "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output

    lines = (vault_dir / PROBLEMS / "1 two sum.md").read_text().splitlines()
    assert lines[0] == "---"
    assert lines[1].startswith("created at: 20")
    assert lines[2:] == [
        "tags:",
        "  - dsa",
        "number: 1",
        "title: Two Sum",
        "difficulty: Easy",
        "topics:",
        "  - Array",
        "  - Hash Table",
        "premium: false",
        "url: https://leetcode.com/problems/two-sum/",
        "---",
        "",
        "# Problem description",
        "",
        "Given `nums` and `target`.",
        "",
        "```",
        "Input: nums = [2,7]",
        "```",
        "",
        "- `2 <= n <= 10^4`",
        "",
        "---",
    ]


def test_premium_without_description(vault_dir):
    result = run("meeting-rooms", "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output
    assert "didn't return a description" in result.output
    text = (vault_dir / PROBLEMS / "252 meeting rooms.md").read_text()
    assert "topics:\npremium: true\n" in text
    assert text.endswith(
        "---\n\n# Problem description\n\n"
        "Premium problem: LeetCode only shows the description when signed in. "
        "See https://leetcode.com/problems/meeting-rooms/\n\n---\n"
    )


def test_unknown_problem(vault_dir):
    result = run("nope", "--vault", str(vault_dir))
    assert result.exit_code == 1
    assert "no problem 'nope'" in result.output
    assert list((vault_dir / PROBLEMS).iterdir()) == []


def test_rejects_non_leetcode(vault_dir):
    result = run("https://app.notion.com/p/40ea39e73411801cab09ff4575e6709c", "--vault", str(vault_dir))
    assert result.exit_code == 1
    assert "not a LeetCode problem URL or slug" in result.output


def test_refuses_to_overwrite(vault_dir):
    existing = vault_dir / PROBLEMS / "1 two sum.md"
    existing.write_text("mine")
    result = run("two-sum", "--vault", str(vault_dir))
    assert result.exit_code == 1
    assert "already exists" in result.output
    assert existing.read_text() == "mine"


def test_extra_tags(vault_dir):
    result = run("two-sum", "-t", "hash-map", "-t", "dsa", "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output
    assert "tags:\n  - dsa\n  - hash-map\nnumber:" in (vault_dir / PROBLEMS / "1 two sum.md").read_text()


@pytest.mark.parametrize(
    "ref",
    [
        "two-sum",
        "https://leetcode.com/problems/two-sum/description/",
        "leetcode.com/problems/two-sum",
    ],
)
def test_accepts_urls_and_slugs(vault_dir, ref):
    result = run(ref, "--vault", str(vault_dir))
    assert result.exit_code == 0, result.output
    assert (vault_dir / PROBLEMS / "1 two sum.md").is_file()


def test_needs_problems_folder(tmp_path):
    result = run("two-sum", "--vault", str(tmp_path))
    assert result.exit_code == 1
    assert "DSA Problems does not exist" in result.output
    assert list(tmp_path.iterdir()) == []
