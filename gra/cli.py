"""gra command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from gra import github, leetcode, memos, notion, vault
from gra.meta import meta_app

app = typer.Typer(
    add_completion=False,
    help="A small CLI for managing my Obsidian vault.",
    no_args_is_help=True,
)

new_app = typer.Typer(
    help="Create a new page from a template.",
    no_args_is_help=True,
)
app.add_typer(new_app, name="new")

transcripts_app = typer.Typer(
    help="Voice memo transcripts from the voice-memos Worker.",
    no_args_is_help=True,
)
app.add_typer(transcripts_app, name="transcripts")
app.add_typer(meta_app, name="meta")

# Where transcript notes go. Symlinked into the vault, so it isn't under --vault.
TRANSCRIPTS_DIR = Path.home() / "voice-memo-transcripts"

# Folders (relative to the vault root) that GitHub notes go in.
GITHUB_DIR = "Issues and PRs"
REPOS_DIR = "Repos"

# Body of a repo note: an embedded Base listing the PR/issue notes whose
# `repo` matches this note's, so the repo page acts as a hub for them.
REPO_BODY = """
```base
filters:
  and:
    - note.repo == this.repo
    - note.github != "repo"
views:
  - type: table
    name: PRs and issues
    order:
      - note.github
      - note.number
      - note.title
      - note.author
      - note.opened
    sort:
      - property: note.opened
        direction: DESC
```
"""

# Folders (relative to the vault root) that MLSys resource notes go in.
RESOURCES_DIR = "Resources"
BOOKS_DIR = "Books"

# The tag every DSA problem note gets, and the folder (relative to the vault
# root) the notes go in.
DSA_TAG = "dsa"
DSA_DIR = "DSA Problems"

VaultOption = Annotated[
    Path,
    typer.Option(
        "--vault",
        envvar="GRA_VAULT",
        help="Root of the Obsidian vault.",
    ),
]

TagOption = Annotated[
    list[str] | None,
    typer.Option(
        "--tag",
        "-t",
        help="Subject the note is about, lowercase (repeatable), e.g. -t cuda -t cpp.",
    ),
]


@app.callback()
def main() -> None:
    """A small CLI for managing my Obsidian vault."""


def _err(message: str) -> typer.Exit:
    """Print an error to stderr and return an Exit(1) to raise."""
    typer.secho(f"Error: {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code=1)


def _warn(message: str) -> None:
    """Print a warning to stderr."""
    typer.secho(f"Warning: {message}", fg=typer.colors.YELLOW, err=True)


def _tags(tags: list[str] | None) -> list[str]:
    """Validate ``--tag`` values (Obsidian syntax, lowercase), dropping repeats."""
    out: list[str] = []
    for tag in tags or []:
        try:
            vault.check_tag(tag)
        except ValueError as exc:
            raise _err(str(exc))
        if tag not in out:
            out.append(tag)
    return out


@new_app.command("gh")
def new_gh(
    url: Annotated[
        str,
        typer.Argument(help="URL of the GitHub repository, pull request or issue."),
    ],
    tag: TagOption = None,
    vault_dir: VaultOption = vault.DEFAULT_VAULT,
) -> None:
    """Create a note for a GitHub repository, pull request or issue.

    A PR/issue note is written to "Issues and PRs/OWNER-REPO-NUMBER.md" with
    an empty body. A repo note is written to "Repos/OWNER-REPO.md" with an
    embedded Base listing that repo's PR/issue notes. Frontmatter is filled
    from GitHub, using only fields that never change.
    """
    tags = _tags(tag)
    try:
        ref = github.parse_url(url)
    except ValueError as exc:
        raise _err(str(exc))

    # The file name comes from the URL alone, so check it before fetching.
    if ref.kind == "repo":
        path = vault_dir.expanduser() / REPOS_DIR / f"{ref.owner}-{ref.repo}.md"
    else:
        path = (
            vault_dir.expanduser()
            / GITHUB_DIR
            / f"{ref.owner}-{ref.repo}-{ref.number}.md"
        )
    try:
        vault.check_writable(path)
    except (FileExistsError, FileNotFoundError) as exc:
        raise _err(str(exc))

    try:
        data = github.fetch(ref)
    except RuntimeError as exc:
        raise _err(str(exc))

    if not tags:
        _warn("no --tag given; the note won't say what it's about")

    frontmatter: dict[str, object] = {"created at": vault.now()}
    if tags:
        frontmatter["tags"] = tags
    frontmatter |= {
        "github": ref.kind,
        "url": data["url"],
        "repo": ref.slug,
    }
    if ref.kind == "repo":
        parent = data.get("parent")
        frontmatter |= {
            "owner": ref.owner,
            "fork of": f"{parent['owner']['login']}/{parent['name']}"
            if parent
            else None,
        }
        body = REPO_BODY
    else:
        frontmatter |= {
            "number": data["number"],
            "title": data["title"],
            "author": (data.get("author") or {}).get("login", ""),
            "opened": vault.to_local(data["createdAt"]),
        }
        body = ""

    try:
        vault.write_page(path, vault.render(frontmatter, body))
    except (FileExistsError, FileNotFoundError) as exc:
        raise _err(str(exc))

    typer.secho(f"Created {path}", fg=typer.colors.GREEN)


@transcripts_app.command("pull")
def transcripts_pull(
    out_dir: Annotated[
        Path,
        typer.Option(
            "--dir",
            envvar="GRA_TRANSCRIPTS_DIR",
            help="Folder the transcript notes are written to.",
        ),
    ] = TRANSCRIPTS_DIR,
    url: Annotated[
        str,
        typer.Option(
            "--url",
            envvar="VOICE_MEMOS_URL",
            help="Base URL of the voice-memos Worker.",
        ),
    ] = memos.DEFAULT_URL,
    token: Annotated[
        str | None,
        typer.Option(
            "--token",
            envvar="VOICE_MEMOS_TOKEN",
            show_default=False,
            help="The Worker's API token (better set as VOICE_MEMOS_TOKEN).",
        ),
    ] = None,
) -> None:
    """Pull transcripts that aren't in the transcripts folder yet.

    Each memo becomes "<key>.md" (its three-word key, e.g.
    amber-falcon-river.md) with when it was recorded in the frontmatter and
    the cleaned transcript as the body. A memo whose note already exists is
    skipped, so edited notes are never overwritten; memos still being
    transcribed are picked up next time.
    """
    if not token:
        raise _err("no API token: set VOICE_MEMOS_TOKEN (or pass --token)")
    out_dir = out_dir.expanduser()
    if not out_dir.is_dir():
        raise _err(f"{out_dir} does not exist")

    client = memos.Client(url, token)
    pulled = waiting = 0
    try:
        for memo in client.memos():
            path = out_dir / f"{memo['key']}.md"
            if path.exists():
                continue
            if not memo.get("recorded"):
                _warn(f"{memo['key']} has no recording date; skipping it")
                continue
            if not memo.get("transcribed"):
                waiting += 1
                continue

            frontmatter: dict[str, object] = {
                "created at": vault.now(),
                "recorded": vault.to_local(memo["recorded"]),
                "title": None
                if memos.is_default_title(memo.get("title"))
                else memo["title"],
            }
            body = f"\n{client.transcript(memo['key']).strip()}\n"
            vault.write_page(path, vault.render(frontmatter, body))
            typer.secho(f"Created {path}", fg=typer.colors.GREEN)
            pulled += 1
    except RuntimeError as exc:
        raise _err(str(exc))

    summary = f"Pulled {pulled} transcript{'' if pulled == 1 else 's'}"
    if waiting:
        summary += f"; {waiting} still being transcribed"
    typer.echo(summary)


@new_app.command("resource")
def new_resource(
    page: Annotated[
        str,
        typer.Argument(
            help="URL or ID of a page in the Notion MLSys resources database."
        ),
    ],
    tag: TagOption = None,
    vault_dir: VaultOption = vault.DEFAULT_VAULT,
) -> None:
    """Create a note for a resource in the Notion MLSys resources database.

    Regular resources are written to "Resources/TITLE.md" with frontmatter
    filled from the Notion page, and an empty body. Books (Type = book) are
    written to "Books/TITLE/TITLE.md" in a new folder so additional book notes
    can live alongside it. The page's Topic is not copied: Notion's topics are
    a separate vocabulary, so tags come only from --tag. Status is left out on
    purpose, since it changes over time.
    """
    tags = _tags(tag)
    try:
        ref = notion.parse_ref(page)
    except ValueError as exc:
        raise _err(str(exc))

    try:
        fields = notion.resource_fields(notion.fetch(ref))
    except RuntimeError as exc:
        raise _err(str(exc))

    if not fields["title"]:
        raise _err(f"Notion page {ref.id} has no Title")
    try:
        stem = vault.safe_filename(fields["title"])
    except ValueError as exc:
        raise _err(str(exc))

    is_book = (fields["type"] or "").strip().lower() == "book"
    root = vault_dir.expanduser()
    if is_book:
        books_dir = root / BOOKS_DIR
        if not books_dir.is_dir():
            raise _err(f"{books_dir} does not exist")
        book_dir = books_dir / stem
        if book_dir.exists():
            raise _err(f"{book_dir} already exists")
        path = book_dir / f"{stem}.md"
    else:
        folder = root / RESOURCES_DIR
        if not folder.is_dir():
            raise _err(f"{folder} does not exist")
        path = folder / f"{stem}.md"
        try:
            vault.check_writable(path)
        except (FileExistsError, FileNotFoundError) as exc:
            raise _err(str(exc))

    frontmatter: dict[str, object] = {"created at": vault.now()}
    if tags:
        frontmatter["tags"] = tags
    frontmatter |= {
        "resource": fields["type"],
        "notion": ref.url,
        "url": fields["url"],
        "title": fields["title"],
    }

    if is_book:
        book_dir.mkdir()

    try:
        vault.write_page(path, vault.render(frontmatter))
    except (FileExistsError, FileNotFoundError) as exc:
        raise _err(str(exc))

    typer.secho(f"Created {path}", fg=typer.colors.GREEN)


@new_app.command("dsa")
def new_dsa(
    problem_ref: Annotated[
        str,
        typer.Argument(
            metavar="PROBLEM",
            help="LeetCode problem URL or slug, e.g. https://leetcode.com/problems/two-sum/ or two-sum.",
        ),
    ],
    tag: TagOption = None,
    vault_dir: VaultOption = vault.DEFAULT_VAULT,
) -> None:
    """Create a note for a LeetCode problem.

    The note goes in "DSA Problems/" as "NUMBER title.md" in lowercase
    (e.g. "1 two sum.md"), tagged dsa plus any --tag, with frontmatter filled from
    LeetCode and a body holding the problem description, then a --- rule to
    write under. LeetCode withholds premium problems' descriptions, so those
    get a note saying so instead.
    """
    tags = _tags([DSA_TAG, *(tag or [])])
    try:
        slug = leetcode.parse_slug(problem_ref)
    except ValueError as exc:
        raise _err(str(exc))

    try:
        problem = leetcode.fetch(slug)
    except (LookupError, RuntimeError) as exc:
        raise _err(str(exc))

    try:
        stem = vault.safe_filename(f"{problem.number} {problem.title.lower()}")
    except ValueError as exc:
        raise _err(str(exc))

    path = vault_dir.expanduser() / DSA_DIR / f"{stem}.md"
    try:
        vault.check_writable(path)
    except (FileExistsError, FileNotFoundError) as exc:
        raise _err(str(exc))

    frontmatter: dict[str, object] = {
        "created at": vault.now(),
        "tags": tags,
        "number": problem.number,
        "title": problem.title,
        "difficulty": problem.difficulty,
        "topics": [t.name for t in problem.tags] or None,
        "premium": problem.paid_only,
        "url": problem.url,
    }

    if problem.content:
        description = leetcode.to_markdown(problem.content)
    else:
        description = f"Premium problem: LeetCode only shows the description when signed in. See {problem.url}"
        _warn("LeetCode didn't return a description (premium problem); the note says so instead")
    body = f"\n# Problem description\n\n{description}\n\n---\n"

    try:
        vault.write_page(path, vault.render(frontmatter, body))
    except (FileExistsError, FileNotFoundError) as exc:
        raise _err(str(exc))

    typer.secho(f"Created {path}", fg=typer.colors.GREEN)
