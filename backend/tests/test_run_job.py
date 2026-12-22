"""run-job.sh: a Lab run that finishes no specialist work must not report success."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

RUNNER = Path(__file__).resolve().parents[2] / "deploy" / "run-job.sh"

pytestmark = pytest.mark.skipif(shutil.which("zsh") is None, reason="run-job.sh needs zsh")

# Serves the agenda stamp for /research/team and records every call it gets.
_CURL = """#!/bin/zsh
print -r -- "$*" >> "$HOME/curl.log"
[[ "$*" == *api/research/team* ]] && cat "$HOME/team.json"
exit 0
"""


def _run(home: Path, job: str, claude: str) -> tuple[int, str, str]:
    cfg, bin_dir = home / ".config/shc", home / ".local/bin"
    for d in (cfg / "jobs", bin_dir, home / "Library/Logs", home / "Projects/savage-health-center"):
        d.mkdir(parents=True)
    (cfg / "claude-oauth").write_text("x")
    (cfg / "ntfy-topic").write_text("topic")
    (cfg / "jobs" / f"{job}.md").write_text("prompt")
    (cfg / "jobs" / f"{job}.conf").write_text("TOOLS=Read\nTURNS=1\n")
    (home / "team.json").write_text('[{"agenda":{"updated_at":"day-1"}}]')
    for name, body in (("curl", _CURL), ("claude", f"#!/bin/zsh\n{claude}\n")):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    done = subprocess.run(
        ["zsh", str(RUNNER), job],
        env={"HOME": str(home), "PATH": os.environ["PATH"]},
        timeout=60,
        check=False,
    )
    log = (home / "Library/Logs" / f"shc-{job}.log").read_text()
    return done.returncode, log, (home / "curl.log").read_text()


_WRITES = """print '[{"agenda":{"updated_at":"day-2"}}]' > "$HOME/team.json" """


def test_lab_run_without_an_agenda_update_fails_and_alerts(tmp_path: Path) -> None:
    rc, log, calls = _run(tmp_path, "lab", "exit 0")
    assert rc == 3 and "=== exit 3" in log
    assert "lab job finished exit 3" in calls and "ntfy.sh/topic" in calls


def test_lab_run_that_updates_an_agenda_passes_quietly(tmp_path: Path) -> None:
    rc, _, calls = _run(tmp_path, "lab", _WRITES)
    assert rc == 0 and "ntfy.sh" not in calls


def test_lab_output_that_cannot_be_checked_alerts(tmp_path: Path) -> None:
    rc, _, calls = _run(tmp_path, "lab", ': > "$HOME/team.json"')
    assert rc == 3 and "ntfy.sh/topic" in calls


def test_a_claude_failure_keeps_its_own_exit_code(tmp_path: Path) -> None:
    assert _run(tmp_path, "lab", "exit 7")[0] == 7


def test_other_jobs_are_not_held_to_the_agenda_check(tmp_path: Path) -> None:
    assert _run(tmp_path, "coach", "exit 0")[0] == 0


def test_subagents_run_in_the_foreground(tmp_path: Path) -> None:
    """Background subagents are killed 10 minutes after the last turn, with exit 0."""
    _, log, _ = _run(tmp_path, "coach", 'print "bg=$CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"')
    assert "bg=1" in log
