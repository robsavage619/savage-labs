"""Phone actions: the runner log parser, the double-run guard, the test record."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from shc.api.routers import phone

LOG = """=== 2026-01-01 07:30:00 coach
old reply
=== exit 0
=== 2026-01-01 09:30:00 coach
Nothing owed: plan already loaded
=== exit 0
"""


def test_last_run_is_the_newest_only() -> None:
    assert phone.last_run(LOG) == {
        "started": "2026-01-01 09:30:00",
        "exit_code": 0,
        "reply": "Nothing owed: plan already loaded",
    }
    cut_off = phone.last_run(LOG + "=== 2026-01-01 11:30:00 coach\n")
    assert cut_off is not None and cut_off["exit_code"] is None
    assert phone.last_run("") is None


def test_a_second_run_is_refused(tmp_path, monkeypatch) -> None:
    runner = tmp_path / "run-job.sh"
    runner.touch()
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs/generate.md").touch()
    spawned: list = []
    monkeypatch.setattr(phone, "RUNNER", runner)
    monkeypatch.setattr(phone.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    monkeypatch.setattr(phone, "_coach_running", lambda: True)
    with pytest.raises(HTTPException) as e:
        asyncio.run(phone.run_coach())
    assert e.value.status_code == 409 and not spawned
    monkeypatch.setattr(phone, "_coach_running", lambda: False)
    asyncio.run(phone.run_coach())
    assert spawned == [(["/bin/zsh", str(runner), "generate"],)]


def test_hr_test_needs_four_plausible_readings() -> None:
    phone.HrTest(machine="bike", load="100 W", readings=[110, 112, 113, 115])
    for bad in ([110, 112, 113], [110, 112, 113, 12]):
        with pytest.raises(ValidationError):
            phone.HrTest(machine="bike", load="100 W", readings=bad)


def test_hr_test_replaces_the_same_day(conn) -> None:
    for mean in (110.0, 112.0):
        conn.execute(
            "INSERT OR REPLACE INTO hr_test VALUES "
            "('2026-01-01', 'bike', '100 W', 1, 1, 1, 1, ?, NULL)",
            [mean],
        )
    assert conn.execute("SELECT mean_bpm FROM hr_test").fetchall() == [(112.0,)]


def test_generate_job_allows_every_command_it_is_told_to_run() -> None:
    jobs = Path(__file__).parents[2] / "deploy/jobs"
    if not jobs.exists():
        pytest.skip("deploy/ is not next to this copy of the tests")
    told = re.findall(r"^[A-Z]\. (curl .+)$", (jobs / "generate.md").read_text(), re.M)
    allowed = re.findall(r"Bash\((curl [^)]+)\)", (jobs / "generate.conf").read_text())
    assert told and sorted(told) == sorted(allowed)
    assert re.search(r"^rm -f .*plan\.json", (jobs / "generate.conf").read_text(), re.M)
