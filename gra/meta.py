"""`gra meta`: edit YAML frontmatter of existing notes, line by line.

Every command is a dry run that prints a diff unless ``--apply`` is given.
With ``--apply``, gra refuses to write unless every file it would change is
tracked by git and has no uncommitted changes, so a run can always be
reviewed with ``git diff`` and undone with ``git restore``.
"""

from __future__ import annotations

import difflib
import os
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

import typer

from gra import frontmatter as fm
from gra.vault import DEFAULT_VAULT

meta_app = typer.Typer(
    help=(
        "Edit YAML frontmatter of existing notes without touching their bodies. "
        "Dry run (prints a diff) unless --apply."
    ),
    no_args_is_help=True,
)

# Obsidian tag syntax: letters, digits, _, - and / for nesting, and at least
# one character that isn't a digit.
_TAG_RE = re.compile(r"^(?!/)(?!.*//)(?!.*/$)[\w/-]*[^\W\d][\w/-]*$")


# --- options -------------------------------------------------------------------

VaultOption = Annotated[
    Path,
    typer.Option("--vault", envvar="GRA_VAULT", help="Root of the Obsidian vault."),
]
PathOption = Annotated[
    list[Path] | None,
    typer.Option(
        "--path",
        "-p",
        help="File or folder to edit, relative to the vault (repeatable). Default: the whole vault.",
    ),
]
HasOption = Annotated[
    list[str] | None,
    typer.Option("--has", help="Only notes that have this key (repeatable)."),
]
WhereOption = Annotated[
    list[str] | None,
    typer.Option(
        "--where",
        help="Only notes where KEY is VALUE or a list containing it, as KEY=VALUE (repeatable).",
    ),
]
RecurseOption = Annotated[
    bool,
    typer.Option(
        "--recurse/--no-recurse", help="Descend into subfolders of each --path."
    ),
]
ApplyOption = Annotated[
    bool,
    typer.Option("--apply", help="Write the changes. Without it, only show the diff."),
]


# --- helpers -------------------------------------------------------------------


def _err(message: str) -> typer.Exit:
    typer.secho(f"Error: {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code=1)


def _note(message: str, color: str | None = None) -> None:
    typer.secho(message, fg=color, err=True)


def _walk(folder: Path, recurse: bool) -> Iterator[Path]:
    """Markdown files under ``folder``, skipping hidden folders and symlinks."""
    for root, dirs, files in os.walk(folder, followlinks=False):
        root_path = Path(root)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".") and not (root_path / d).is_symlink()
        )
        for name in sorted(files):
            path = root_path / name
            if name.endswith(".md") and not path.is_symlink():
                yield path
        if not recurse:
            break


def select_files(vault: Path, paths: list[Path] | None, recurse: bool) -> list[Path]:
    """Resolve ``--path`` arguments to Markdown files inside the vault."""
    vault = vault.resolve()
    found: dict[Path, None] = {}
    for given in paths or [Path(".")]:
        path = given if given.is_absolute() else vault / given
        if path.is_symlink():
            raise _err(f"{given} is a symlink; gra meta doesn't follow symlinks")
        resolved = path.resolve()
        if not resolved.is_relative_to(vault):
            raise _err(f"{given} is outside the vault")
        if resolved.is_dir():
            for file in _walk(resolved, recurse):
                found[file] = None
        elif resolved.is_file():
            if resolved.suffix != ".md":
                raise _err(f"{given} isn't a Markdown file")
            found[resolved] = None
        else:
            raise _err(f"{given} doesn't exist")
    return list(found)


def _parse_where(where: list[str] | None) -> list[tuple[str, str]]:
    pairs = []
    for item in where or []:
        key, sep, value = item.partition("=")
        if not sep or not key:
            raise _err(f"--where {item!r} should look like KEY=VALUE")
        pairs.append((key, value))
    return pairs


def _selected(doc: fm.Document, has: list[str], where: list[tuple[str, str]]) -> bool:
    data = doc.data
    return all(k in data for k in has) and all(
        k in data and fm.matches(data[k], v) for k, v in where
    )


def _tag_problems(edit: fm.Edit, old: fm.Document | None) -> list[str]:
    """Invalid tags this edit writes (tags that were already there are left alone)."""
    new_tags = fm.as_list(edit.document.data.get("tags"))
    old_tags = {str(t) for t in fm.as_list(old.data.get("tags"))} if old else set()
    bad = []
    for tag in new_tags:
        if str(tag) in old_tags:
            continue
        if not isinstance(tag, str) or not _TAG_RE.match(tag):
            bad.append(
                f"{tag!r} isn't a valid tag (letters, digits, _ - and /, not all digits)"
            )
    return bad


def _uppercase_tags(edit: fm.Edit) -> list[str]:
    return [
        t
        for t in fm.as_list(edit.document.data.get("tags"))
        if isinstance(t, str) and t != t.lower()
    ]


def _git(vault: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(vault), *args], capture_output=True, text=True, check=False
    )


def _check_git(vault: Path, rels: list[str]) -> None:
    """Refuse unless every file is tracked and has no uncommitted changes."""
    if _git(vault, "rev-parse", "--show-toplevel").returncode != 0:
        raise _err(
            f"{vault} isn't a git repository; refusing to write without a way back"
        )
    tracked = set(_git(vault, "ls-files", "-z", "--", *rels).stdout.split("\0")) - {""}
    untracked = [r for r in rels if r not in tracked]
    if untracked:
        raise _err(
            "refusing to write files git doesn't track (they couldn't be restored):\n  "
            + "\n  ".join(untracked)
        )
    dirty = _git(vault, "status", "--porcelain", "-z", "--", *rels).stdout.split("\0")
    dirty = [entry[3:] for entry in dirty if entry]
    if dirty:
        raise _err(
            "refusing to write files with uncommitted changes (commit or stash them first):\n  "
            + "\n  ".join(dirty)
        )


def _write_atomically(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.gra-tmp")
    tmp.write_text(text, encoding="utf-8", newline="")
    shutil.copymode(path, tmp)
    os.replace(tmp, path)
    if path.read_text(encoding="utf-8", newline="") != text:
        raise _err(f"{path} doesn't read back as written")


def _print_diff(rel: str, edit: fm.Edit) -> None:
    diff = difflib.unified_diff(
        edit.old.splitlines(keepends=True),
        edit.new.splitlines(keepends=True),
        fromfile=f"a/{rel}",
        tofile=f"b/{rel}",
    )
    for line in diff:
        if not line.endswith("\n"):
            line += "\n\\ No newline at end of file\n"
        color = None
        if line.startswith(("+++", "---")):
            color = typer.colors.BRIGHT_WHITE
        elif line.startswith("+"):
            color = typer.colors.GREEN
        elif line.startswith("-"):
            color = typer.colors.RED
        elif line.startswith("@@"):
            color = typer.colors.CYAN
        typer.secho(line, fg=color, nl=False)


def run(
    op: fm.Op,
    *,
    vault: Path,
    paths: list[Path] | None,
    has: list[str] | None,
    where: list[str] | None,
    recurse: bool,
    apply: bool,
    create: bool = False,
) -> None:
    """Run ``op`` over the selected notes: show the diff, and write it with ``apply``."""
    vault = vault.expanduser()
    if not vault.is_dir():
        raise _err(f"vault {vault} doesn't exist")
    vault = vault.resolve()
    files = select_files(vault, paths, recurse)
    has = has or []
    where_pairs = _parse_where(where)

    changes: list[tuple[Path, str, fm.Edit]] = []
    errors: list[tuple[str, str]] = []
    no_frontmatter = 0
    unchanged = 0
    uppercase: list[str] = []

    for path in files:
        rel = path.relative_to(vault).as_posix()
        try:
            text = path.read_text(encoding="utf-8", newline="")
        except UnicodeDecodeError:
            errors.append((rel, "not valid UTF-8"))
            continue
        try:
            old = fm.parse(text)
            if old is None and not create:
                no_frontmatter += 1
                continue
            if old is not None and not _selected(old, has, where_pairs):
                continue
            if old is None and (has or where_pairs):
                continue
            edit = fm.apply(text, op, create=create)
        except (fm.FrontmatterError, fm.OpError) as exc:
            errors.append((rel, str(exc)))
            continue
        except AssertionError as exc:
            errors.append((rel, f"gra bug, verification failed: {exc}"))
            continue

        if edit is None or not edit.changed:
            unchanged += 1
            continue
        bad = _tag_problems(edit, old)
        if bad:
            errors.extend((rel, problem) for problem in bad)
            continue
        if _uppercase_tags(edit):
            uppercase.append(rel)
        changes.append((path, rel, edit))

    for _, rel, edit in changes:
        _print_diff(rel, edit)

    for rel, problem in errors:
        _note(f"error: {rel}: {problem}", typer.colors.RED)
    if uppercase:
        _note(
            f"warning: {len(uppercase)} file(s) will have uppercase tags; Bases groups "
            "tags case-sensitively, so prefer lowercase",
            typer.colors.YELLOW,
        )

    summary = f"{len(changes)} to change, {unchanged} unchanged"
    if no_frontmatter:
        summary += f", {no_frontmatter} without frontmatter skipped"
    if errors:
        summary += f", {len(errors)} error(s)"
    _note(summary)

    if not apply:
        if changes:
            _note(
                "Dry run: nothing written. Re-run with --apply to write these changes."
            )
        if errors:
            raise typer.Exit(code=1)
        return

    if errors:
        raise _err("not writing anything until the errors above are resolved")
    if not changes:
        return
    _check_git(vault, [rel for _, rel, _ in changes])
    for path, _, edit in changes:
        _write_atomically(path, edit.new)
    _note(
        f"Wrote {len(changes)} file(s). Review with `git diff`; undo with `git restore`.",
        typer.colors.GREEN,
    )


def _key(key: str) -> str:
    try:
        return fm.check_key(key)
    except ValueError as exc:
        raise _err(str(exc)) from exc


def _values(values: list[str]) -> list[str]:
    try:
        return [fm.check_value(v) for v in values]
    except ValueError as exc:
        raise _err(str(exc)) from exc


def _require_selection(paths, has, where) -> None:
    if not (paths or has or where):
        raise _err(
            "say which notes with --path, --has or --where (use --path . for the whole vault)"
        )


# --- commands ------------------------------------------------------------------


@meta_app.command("set")
def set_cmd(
    key: Annotated[str, typer.Argument(help="Key to set.")],
    values: Annotated[list[str], typer.Argument(help="Value, or several for a list.")],
    as_list: Annotated[
        bool, typer.Option("--list", help="Write a list even for a single value.")
    ] = False,
    create: Annotated[
        bool, typer.Option("--create", help="Add frontmatter to notes that have none.")
    ] = False,
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Set KEY to VALUE (or a list of VALUEs), replacing what's there."""
    _require_selection(paths, has, where)
    vals = _values(values)
    value = vals if as_list or len(vals) > 1 else vals[0]
    run(
        fm.set_(_key(key), value),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
        create=create,
    )


@meta_app.command("add")
def add_cmd(
    key: Annotated[str, typer.Argument(help="List key to add to.")],
    values: Annotated[list[str], typer.Argument(help="Values to add.")],
    create: Annotated[
        bool, typer.Option("--create", help="Add frontmatter to notes that have none.")
    ] = False,
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Add VALUEs to list KEY (creating it if missing), skipping ones already there."""
    _require_selection(paths, has, where)
    run(
        fm.add(_key(key), _values(values)),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
        create=create,
    )


@meta_app.command("drop")
def drop_cmd(
    key: Annotated[str, typer.Argument(help="Key to remove values from.")],
    values: Annotated[list[str], typer.Argument(help="Values to remove.")],
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Remove VALUEs from KEY. A key left empty is removed."""
    run(
        fm.drop(key, values),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
    )


@meta_app.command("replace")
def replace_cmd(
    key: Annotated[str, typer.Argument(help="Key whose value to replace.")],
    old: Annotated[str, typer.Argument(help="Value to replace.")],
    new: Annotated[str, typer.Argument(help="Replacement value.")],
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Replace OLD with NEW in KEY (a single value, or an item in a list)."""
    run(
        fm.replace(key, old, _values([new])[0]),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
    )


@meta_app.command("remove")
def remove_cmd(
    key: Annotated[str, typer.Argument(help="Key to remove.")],
    if_empty: Annotated[
        bool, typer.Option("--if-empty", help="Only where the key has no value.")
    ] = False,
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Remove KEY entirely. Frontmatter left with no keys is removed too."""
    run(
        fm.remove(key, if_empty=if_empty),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
    )


@meta_app.command("rename")
def rename_cmd(
    old: Annotated[str, typer.Argument(help="Key to rename.")],
    new: Annotated[str, typer.Argument(help="New name.")],
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Rename key OLD to NEW, keeping its value exactly as written."""
    run(
        fm.rename(old, _key(new)),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
    )


@meta_app.command("move")
def move_cmd(
    src: Annotated[str, typer.Argument(help="Key to move values out of.")],
    dest: Annotated[str, typer.Argument(help="List key to move them into.")],
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    apply: ApplyOption = False,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Move SRC's values into list DEST and remove SRC.

    If DEST doesn't exist yet it takes SRC's place; an empty SRC is just removed.
    """
    run(
        fm.move(src, _key(dest)),
        vault=vault,
        paths=paths,
        has=has,
        where=where,
        recurse=recurse,
        apply=apply,
    )


@meta_app.command("values")
def values_cmd(
    key: Annotated[str, typer.Argument(help="Key to list values of.")],
    paths: PathOption = None,
    has: HasOption = None,
    where: WhereOption = None,
    recurse: RecurseOption = True,
    vault: VaultOption = DEFAULT_VAULT,
) -> None:
    """Count the values of KEY across notes (read-only)."""
    vault = vault.expanduser().resolve()
    counts: Counter[str] = Counter()
    empty = 0
    errors = 0
    where_pairs = _parse_where(where)
    for path in select_files(vault, paths, recurse):
        try:
            doc = fm.parse(path.read_text(encoding="utf-8", newline=""))
        except (fm.FrontmatterError, UnicodeDecodeError) as exc:
            errors += 1
            _note(
                f"error: {path.relative_to(vault).as_posix()}: {exc}", typer.colors.RED
            )
            continue
        if (
            doc is None
            or key not in doc.data
            or not _selected(doc, has or [], where_pairs)
        ):
            continue
        items = fm.as_list(doc.data[key])
        if not items:
            empty += 1
        counts.update(str(item) for item in items)
    for value, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        typer.echo(f"{count:>5}  {value}")
    if empty:
        _note(f"{empty} note(s) have {key!r} with no value")
    if errors:
        raise typer.Exit(code=1)
