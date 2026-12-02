import json

import pytest

from gra import leetcode



@pytest.fixture
def fake_leetcode(monkeypatch):
    question = {
        "questionFrontendId": "252",
        "title": "Meeting Rooms",
        "titleSlug": "meeting-rooms",
        "difficulty": "Easy",
        "isPaidOnly": True,
        "topicTags": [{"name": "Array", "slug": "array"}, {"name": "Sorting", "slug": "sorting"}],
    }

    def post(body):
        slug = json.loads(body)["variables"]["slug"]
        return json.dumps({"data": {"question": question if slug == "meeting-rooms" else None}}).encode()

    monkeypatch.setattr(leetcode, "_post", post)

@pytest.mark.parametrize(
    "arg",
    [
        "two-sum",
        "https://leetcode.com/problems/two-sum/",
        "https://leetcode.com/problems/two-sum/description/",
        "https://leetcode.com/problems/two-sum/description/?envType=study-plan",
        "leetcode.com/problems/two-sum",
        "https://www.leetcode.com/problems/two-sum",
        "  two-sum  ",
    ],
)
def test_parse_slug(arg):
    assert leetcode.parse_slug(arg) == "two-sum"


@pytest.mark.parametrize(
    "arg",
    ["Two Sum", "https://example.com/problems/two-sum/", "https://leetcode.com/two-sum", "", "https://leetcode.com/problems/"],
)
def test_parse_slug_rejects(arg):
    with pytest.raises(ValueError):
        leetcode.parse_slug(arg)


def test_fetch(fake_leetcode):
    problem = leetcode.fetch("meeting-rooms")
    assert problem.number == 252
    assert problem.title == "Meeting Rooms"
    assert problem.paid_only is True
    assert [t.name for t in problem.tags] == ["Array", "Sorting"]
    assert problem.url == "https://leetcode.com/problems/meeting-rooms/"


def test_fetch_missing(fake_leetcode):
    with pytest.raises(LookupError, match="no problem 'nope'"):
        leetcode.fetch("nope")


def test_fetch_api_error(monkeypatch):
    monkeypatch.setattr(
        leetcode, "_post", lambda body: json.dumps({"data": None, "errors": [{"message": "rate limited"}]}).encode()
    )
    with pytest.raises(RuntimeError, match="rate limited"):
        leetcode.fetch("two-sum")


def test_fetch_not_json(monkeypatch):
    monkeypatch.setattr(leetcode, "_post", lambda body: b"<html>")
    with pytest.raises(RuntimeError, match="did not return JSON"):
        leetcode.fetch("two-sum")


def test_fetch_missing_fields(monkeypatch):
    monkeypatch.setattr(leetcode, "_post", lambda body: json.dumps({"data": {"question": {"title": "x"}}}).encode())
    with pytest.raises(RuntimeError, match="missing fields"):
        leetcode.fetch("two-sum")


def test_to_markdown():
    html = (
        "<p>Return <em>indices</em> of <code>nums</code>&nbsp;that sum to <code>target</code>.</p>\n\n"
        "<p>&nbsp;</p>\n<p><strong class=\"example\">Example 1:</strong></p>\n"
        "<img alt=\"\" src=\"https://assets.leetcode.com/x.jpg\" style=\"width: 300px;\" />\n"
        "<pre>\n<strong>Input:</strong> nums = [2,7], target = 9\n<strong>Output:</strong> [0,1]\n</pre>\n\n"
        "<p><strong>Constraints:</strong></p>\n<ul>\n\t<li><code>2 &lt;= nums.length &lt;= 10<sup>4</sup></code></li>\n"
        "\t<li><code>a<sub>i</sub></code></li>\n</ul>\n\n"
        "<strong>Follow-up:&nbsp;</strong>Can you do better?"
    )
    assert leetcode.to_markdown(html) == (
        "Return *indices* of `nums` that sum to `target`.\n\n"
        "**Example 1:**\n\n"
        "![](https://assets.leetcode.com/x.jpg)\n\n"
        "```\nInput: nums = [2,7], target = 9\nOutput: [0,1]\n```\n\n"
        "**Constraints:**\n\n"
        "- `2 <= nums.length <= 10^4`\n"
        "- `a_i`\n\n"
        "**Follow-up:** Can you do better?"
    )


def test_fetch_content(monkeypatch):
    question = {
        "questionFrontendId": "1", "title": "Two Sum", "titleSlug": "two-sum", "difficulty": "Easy",
        "isPaidOnly": False, "topicTags": [], "content": "<p>Hi</p>",
    }
    monkeypatch.setattr(leetcode, "_post", lambda body: json.dumps({"data": {"question": question}}).encode())
    assert leetcode.fetch("two-sum").content == "<p>Hi</p>"
    question["content"] = None
    assert leetcode.fetch("two-sum").content is None
