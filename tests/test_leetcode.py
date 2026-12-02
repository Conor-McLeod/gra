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
