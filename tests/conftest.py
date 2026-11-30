"""Shared test fixtures."""

import os
import stat
import sys

import pytest


@pytest.fixture
def fake_ntn(tmp_path, monkeypatch):
    """Install a fake `ntn` that prints ``stdout``/``stderr`` and exits with ``code``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def install(stdout="", stderr="", code=0):
        script = bin_dir / "ntn"
        script.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            f"sys.stdout.write({stdout!r})\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.exit({code})\n"
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)

    return install
