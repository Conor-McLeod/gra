"""End-to-end tests for `gra meta`, against a throwaway git repo as the vault."""

import subprocess

import pytest
from typer.testing import CliRunner

from gra.cli import app

TOPIC = (
    "---\ncreated at: 2026-09-08T16:14:00\ndomain:\n  - cuda\n---\nAbout [[CUDA]].\n"
)
EMPTY = "---\ncreated at: 2026-09-08T16:14:00\ndomain: \n---\nNothing yet.\n"
UPPER = "---\ndomain:\n  - DSA\n---\n"
BAD_TAG = "---\ndomain:\n  - GPU kernels\n---\n"
PLAIN = "No frontmatter here.\n"


def git(root, *args):
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            *args,
        ],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def vault_dir(tmp_path):
    root = tmp_path / "vault"
    (root / "Books").mkdir(parents=True)
    (root / ".obsidian").mkdir()
    (root / "topic.md").write_text(TOPIC)
    (root / "empty.md").write_text(EMPTY)
    (root / "plain.md").write_text(PLAIN)
    (root / "Books" / "chapter.md").write_text(TOPIC)
    (root / ".obsidian" / "hidden.md").write_text(TOPIC)
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "init")
    return root


def run(vault, *args):
    return CliRunner().invoke(app, ["meta", *args, "--vault", str(vault)])


def test_dry_run_shows_diff_and_writes_nothing(vault_dir):
    result = run(vault_dir, "move", "domain", "tags")
    assert result.exit_code == 0, result.output
    assert "-domain:" in result.output and "+tags:" in result.output
    assert "3 to change" in result.output
    assert "1 without frontmatter skipped" in result.output
    assert (vault_dir / "topic.md").read_text() == TOPIC


def test_apply_writes_and_skips_hidden_folders(vault_dir):
    result = run(vault_dir, "move", "domain", "tags", "--apply")
    assert result.exit_code == 0, result.output
    assert (vault_dir / "topic.md").read_text() == TOPIC.replace("domain:", "tags:")
    assert (vault_dir / "empty.md").read_text() == (
        "---\ncreated at: 2026-09-08T16:14:00\n---\nNothing yet.\n"
    )
    assert (vault_dir / "plain.md").read_text() == PLAIN
    assert (vault_dir / ".obsidian" / "hidden.md").read_text() == TOPIC


def test_no_recurse_and_path(vault_dir):
    result = run(vault_dir, "move", "domain", "tags", "--no-recurse", "--apply")
    assert result.exit_code == 0, result.output
    assert (vault_dir / "Books" / "chapter.md").read_text() == TOPIC

    result = run(vault_dir, "rename", "domain", "subject", "-p", "Books", "--apply")
    assert result.exit_code == 0, result.output
    assert "subject:" in (vault_dir / "Books" / "chapter.md").read_text()


def test_apply_refuses_dirty_file(vault_dir):
    (vault_dir / "topic.md").write_text(TOPIC + "edited\n")
    result = run(vault_dir, "move", "domain", "tags", "--apply")
    assert result.exit_code == 1
    assert "uncommitted changes" in result.output
    assert (vault_dir / "empty.md").read_text() == EMPTY


def test_apply_refuses_untracked_file(vault_dir):
    (vault_dir / "new.md").write_text(TOPIC)
    result = run(vault_dir, "move", "domain", "tags", "--apply")
    assert result.exit_code == 1
    assert "doesn't track" in result.output
    assert (vault_dir / "topic.md").read_text() == TOPIC


def test_apply_refuses_outside_git(tmp_path):
    (tmp_path / "a.md").write_text(TOPIC)
    result = run(tmp_path, "move", "domain", "tags", "--apply")
    assert result.exit_code == 1
    assert "isn't a git repository" in result.output


def test_errors_block_apply(vault_dir):
    (vault_dir / "broken.md").write_text("---\na: [1\n---\n")
    git(vault_dir, "add", ".")
    git(vault_dir, "commit", "-qm", "broken")
    result = run(vault_dir, "move", "domain", "tags", "--apply")
    assert result.exit_code == 1
    assert "broken.md" in result.output and "invalid YAML" in result.output
    assert (vault_dir / "topic.md").read_text() == TOPIC


def test_invalid_tags_are_errors_and_uppercase_warns(vault_dir):
    (vault_dir / "bad.md").write_text(BAD_TAG)
    (vault_dir / "upper.md").write_text(UPPER)
    git(vault_dir, "add", ".")
    git(vault_dir, "commit", "-qm", "more")

    result = run(vault_dir, "move", "domain", "tags")
    assert result.exit_code == 1
    assert "'GPU kernels' isn't a valid tag" in result.output
    assert "uppercase tags" in result.output

    result = run(
        vault_dir, "replace", "domain", "GPU kernels", "gpu-kernels", "--apply"
    )
    assert result.exit_code == 0, result.output
    git(vault_dir, "commit", "-qam", "rename value")
    result = run(vault_dir, "replace", "domain", "DSA", "dsa", "--apply")
    assert result.exit_code == 0, result.output
    git(vault_dir, "commit", "-qam", "lowercase")
    result = run(vault_dir, "move", "domain", "tags", "--apply")
    assert result.exit_code == 0, result.output
    assert (vault_dir / "bad.md").read_text() == "---\ntags:\n  - gpu-kernels\n---\n"


def test_has_and_where_filters(vault_dir):
    result = run(
        vault_dir, "set", "status", "seen", "--where", "domain=cuda", "--apply"
    )
    assert result.exit_code == 0, result.output
    assert "status: seen" in (vault_dir / "topic.md").read_text()
    assert "status" not in (vault_dir / "empty.md").read_text()


def test_set_and_add_require_a_selection(vault_dir):
    result = run(vault_dir, "set", "status", "x")
    assert result.exit_code == 1
    assert "--path" in result.output


def test_symlinked_folders_are_skipped(vault_dir, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "memo.md").write_text(TOPIC)
    (vault_dir / "memos").symlink_to(outside)
    result = run(vault_dir, "move", "domain", "tags", "--apply")
    assert result.exit_code == 0, result.output
    assert (outside / "memo.md").read_text() == TOPIC

    result = run(vault_dir, "move", "domain", "tags", "-p", "memos")
    assert result.exit_code == 1
    assert "symlink" in result.output


def test_values_counts(vault_dir):
    result = run(vault_dir, "values", "domain")
    assert result.exit_code == 0, result.output
    assert "2  cuda" in result.output
    assert "1 note(s) have 'domain' with no value" in result.output
