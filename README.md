# gra

A small CLI for managing my Obsidian vault.

`gra new` creates pages, written with YAML frontmatter in the format Obsidian
uses and an empty body. It never overwrites an existing page and never
creates folders: it stops with an error if the page already exists or its
folder is missing.

`gra meta` is the only part of gra that changes existing pages, and only
their frontmatter, under the guarantees described below.

## Install

```sh
uv tool install .     # or: uv run gra ...
```

The vault defaults to `~/main-vault`. Set it with `--vault PATH` or the
`GRA_VAULT` environment variable.

## Commands

### `gra new gh <URL> [-t TAG ...]`

Creates a note for a GitHub pull request or issue at
`Issues and PRs/OWNER-REPO-NUMBER.md`.

```sh
gra new gh https://github.com/pytorch/pytorch/pull/12345 -t cuda -t cpp
```

```yaml
created at: 2026-10-21T14:03:12
tags:
  - cuda
  - cpp
github: pr            # or issue
url: https://github.com/pytorch/pytorch/pull/12345
repo: pytorch/pytorch
number: 12345
title: ...
author: ...
opened: 2026-10-01T09:30:00
```

- Only fields that never change are copied, so notes don't go stale.
- `-t/--tag` can be repeated. Tags must be valid Obsidian tags and
  lowercase (`gpu`, not `GPU`); gra stops with an error otherwise. Without
  any, gra warns and leaves `tags` out.
- Requires the GitHub CLI `gh`, signed in with `gh auth login`.

### `gra new resource <NOTION-URL-OR-ID>`

Creates a note for a resource in the Notion database **MLSys resources** at
`Resources/TITLE.md`, or at `Books/TITLE/TITLE.md` when Type is `book`.

```sh
gra new resource https://app.notion.com/p/3fea39e73411819ebc7ec5b1761f5e2e -t cuda
```

```yaml
created at: 2026-10-21T14:03:12
tags:                 # from -t, if given
  - cuda
resource: article     # from Type
notion: https://app.notion.com/p/3fea39e73411819ebc7ec5b1761f5e2e
url: https://simonveitner.substack.com/p/introduction-to-tensor-core-arithmetic
title: Introduction to tensor core arithmetic
```

- The argument can be an `app.notion.com/p/...` or `notion.so/...` page URL
  (query strings such as `?pvs=4` are fine) or a bare page ID. gra refuses
  pages that aren't in MLSys resources.
- The page's Topic is **not** copied. Notion's topics are their own
  vocabulary, kept in Notion; the vault's subject tags come only from
  `-t/--tag` (same rules as `new gh`), and are left out if none are given.
- Status is left out on purpose. It changes over time and stays in Notion.
- The file name is the title with `/ \ : * ? " < > | # ^ [ ]` removed.
- gra only reads from Notion; it never writes to it.
- Requires Notion's CLI [`ntn`](https://ntn.dev), signed in with
  `ntn login`, or with `NOTION_API_TOKEN` set. gra runs
  `ntn api v1/pages/ID` with a pinned Notion API version. `ntn doctor` checks
  the setup.
- The `Resources/` folder (and `Books/` for books) must already exist in the
  vault. For books, gra creates `Books/TITLE/` and stops with an error if it
  already exists.

### `gra new dsa <LEETCODE-URL-OR-SLUG>`

Creates a note for a LeetCode problem in `DSA Problems/`, named
`NUMBER title.md` in lowercase, e.g. `DSA Problems/1 two sum.md`, with
everything filled in from LeetCode. The folder must already exist.

```sh
gra new dsa https://leetcode.com/problems/two-sum/
gra new dsa two-sum
```

```yaml
created at: 2026-12-02T14:03:12
tags:
  - dsa
number: 1
title: Two Sum
difficulty: Easy
topics:               # LeetCode's topic tags
  - Array
  - Hash Table
premium: false
url: https://leetcode.com/problems/two-sum/
```

The body is the problem description, converted from LeetCode's HTML to
Markdown, followed by a rule to write your notes under:

```markdown
# Problem description

Given an array of integers `nums` and an integer `target`, return ...

---
```

- Takes a `leetcode.com/problems/SLUG/...` URL (anything after the slug is
  ignored) or a bare slug.
- Superscripts and subscripts become `10^4` and `a_i`, since they're mostly
  inside inline code, where Markdown can't render HTML. Images stay as links to
  LeetCode's servers; they aren't downloaded into the vault.
- LeetCode withholds premium problems' descriptions without a signed-in
  session, so for those the section says so and links to the problem, with a
  warning.
- `tags` is always `dsa`, plus any `-t/--tag` (same rules as `new gh`).
- Metadata comes from LeetCode's public GraphQL API; no login is needed.
- Review tracking lives in the separate `dsa` CLI, not the vault.

### `gra meta`: edit frontmatter

Edits the YAML frontmatter of existing notes without touching anything else.

```sh
gra meta values tags                          # count a key's values (read-only)
gra meta move domain tags                     # dry run: print the diff
gra meta move domain tags --apply             # write it
gra meta replace tags gpu cuda --apply
gra meta remove type --if-empty --no-recurse --apply
gra meta rename opened published -p "Issues and PRs" --apply
gra meta set status seen --where tags=cuda --apply
gra meta add tags python/stdlib -p os.md -p sys.md --apply
gra meta drop tags draft --has tags --apply
```

| Command | Does |
|---|---|
| `set KEY VALUE...` | Set a value, or a list with several values or `--list`. `--create` adds frontmatter to notes without any. |
| `add KEY VALUE...` | Add items to a list key, creating it if missing and skipping items already there. |
| `drop KEY VALUE...` | Remove items. A key left empty is removed. |
| `replace KEY OLD NEW` | Replace a single value, or an item in a list. |
| `remove KEY` | Remove a key. `--if-empty` only where it has no value. |
| `rename OLD NEW` | Rename a key. Its value lines are kept exactly as written. |
| `move SRC DEST` | Move SRC's values into list DEST and remove SRC. If DEST is missing it takes SRC's place; an empty SRC is just removed. |
| `values KEY` | Count values across notes. Read-only. |

**Which notes.** By default, every Markdown file in the vault (`--no-recurse`
for the root only). Narrow it with `-p/--path` (a file or folder, repeatable),
`--has KEY` and `--where KEY=VALUE` (VALUE, or a list containing it). `set` and
`add` refuse to run without one of these; use `-p .` for the whole vault.
Hidden folders (`.obsidian`, `.git`, ...) and symlinks are never followed, so
the symlinked voice memo transcripts, which aren't in git, are out of reach.

**Line-level edits.** The frontmatter is split into one block per key (the
key line and its indented or `- ` lines). Only the blocks for the keys an
edit touches are rewritten; every other line, including comments, quoting,
blank lines and the whole body, is kept byte for byte. A removed key's lines
are deleted, and frontmatter left with no keys is removed along with its
fences.

**Safety.**

- Dry run by default: the diff is printed and nothing is written until
  `--apply`.
- The block split is only trusted when parsing each block alone agrees with
  parsing the whole frontmatter. Files that don't fit are refused, not
  guessed at: invalid YAML, duplicate keys, block scalars with blank lines,
  CRLF line endings, a byte-order mark, or no closing `---`. Any refusal
  blocks `--apply` for the whole run.
- Every edit is re-parsed before it's written: the body must be unchanged
  and the data exactly what the operation intended.
- `--apply` refuses unless every file it would change is tracked by git and
  has no uncommitted changes, so every run is one reviewable `git diff` and
  can be undone with `git restore`.
- Files are written atomically (temp file, then rename) and read back.
- Writing `tags` checks Obsidian's tag syntax (letters, digits, `_`, `-` and
  `/` for nesting; not all digits), so `move domain tags` stops on values like
  `GPU kernels` until they're replaced. Uppercase tags get a warning: Bases
  matches tags case-insensitively but groups them case-sensitively.

## Development

```sh
uv run pytest
```
