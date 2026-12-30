"""The morning journal: which questions today needs, their answers, and pain exclusions.

Fixed answers, pain and soreness live on ``daily_checkin``. Medication is assumed taken at
the listed dose; only exceptions are stored. Every answer is dated by the morning it was
given, so "yesterday" behaviors join to that night's recovery.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any

from shc.training.movement_patterns import is_hinge

log = logging.getLogger(__name__)

PAIN_WINDOW_DAYS = 3
PAIN_SWAP_LEVEL = 2
SORENESS_WINDOW_DAYS = 3
SIDE_EFFECT_WINDOW_DAYS = 14
MAX_QUESTIONS = 8
MAX_LAB_QUESTIONS = 2

# Primary muscles whose lifts load a joint region.
REGION_MUSCLES: dict[str, frozenset[str]] = {
    "knee": frozenset({"quads", "hamstrings"}),
    "hip": frozenset({"glutes", "adductors"}),
    "lower_back": frozenset({"lower_back"}),
    "shoulder": frozenset({"front_delts", "side_delts", "rear_delts", "chest"}),
    "elbow": frozenset({"biceps", "triceps"}),
    "wrist": frozenset({"forearms"}),
    "neck": frozenset({"traps"}),
    "ankle": frozenset({"calves"}),
}


def _as_dict(raw: Any) -> dict:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            log.warning("journal: stored JSON is unreadable, ignoring: %r", raw)
            return {}
    return raw if isinstance(raw, dict) else {}


def recent_pain(conn: Any, today: date) -> dict[str, tuple[int, date]]:
    """``region -> (worst severity, day)`` over the last ``PAIN_WINDOW_DAYS`` days."""
    worst: dict[str, tuple[int, date]] = {}
    for day, raw in conn.execute(
        "SELECT date, joint_pain_by_region_json FROM daily_checkin "
        "WHERE date > ? AND date <= ? AND joint_pain_by_region_json IS NOT NULL",
        [today - timedelta(days=PAIN_WINDOW_DAYS), today],
    ).fetchall():
        for region, level in _as_dict(raw).items():
            if int(level) > worst.get(region, (0, day))[0]:
                worst[region] = (int(level), day)
    return worst


def pain_excluded(conn: Any, today: date | None = None) -> dict[str, str]:
    """``exercise -> reason`` for lifts that load a region hurting at level 2 or worse."""
    today = today or date.today()
    hurt = {
        region: found
        for region, found in recent_pain(conn, today).items()
        if found[0] >= PAIN_SWAP_LEVEL
    }
    if not hurt:
        return {}
    out: dict[str, str] = {}
    rows = conn.execute(
        "SELECT exercise_name, muscle FROM exercise_muscle WHERE role = 'primary'"
    ).fetchall()
    for region, (level, day) in hurt.items():
        muscles = REGION_MUSCLES.get(region, frozenset())
        note = f"{region.replace('_', ' ')} pain {level}/3 on {day}"
        for name, muscle in rows:
            if muscle in muscles or (region == "lower_back" and is_hinge(name)):
                out[name] = note
    return out


def regimen(conn: Any, on: date) -> list[dict]:
    """Medications and supplements active on ``on``, from the clinical profile."""
    rows = conn.execute(
        "SELECT name, dose, frequency, started FROM medications "
        "WHERE (started IS NULL OR started <= ?) AND (stopped IS NULL OR stopped > ?) "
        "ORDER BY name",
        [on, on],
    ).fetchall()
    return [
        {
            "name": n,
            "dose": d,
            "frequency": f,
            "started": s.isoformat() if s else None,
            "as_needed": "PRN" in (f or "").upper(),
        }
        for n, d, f, s in rows
    ]


def _trained_muscles(conn: Any, today: date) -> list[str]:
    return [
        m
        for (m,) in conn.execute(
            "SELECT DISTINCT m.muscle FROM workout_sets_dedup s "
            "JOIN exercise_muscle m ON m.exercise_name = s.exercise AND m.role = 'primary' "
            "WHERE s.day_d >= ? AND s.day_d < ? AND NOT COALESCE(s.is_warmup, FALSE) "
            "ORDER BY 1",
            [today - timedelta(days=SORENESS_WINDOW_DAYS), today],
        ).fetchall()
    ]


def _trained_on(conn: Any, day: date) -> bool:
    return bool(
        conn.execute("SELECT 1 FROM workout_sets_dedup WHERE day_d = ? LIMIT 1", [day]).fetchone()
    )


def _recovery_is_low(conn: Any, today: date) -> bool:
    """HRV well under baseline, or a short night, this morning."""
    from shc import research

    hrv = research.series(conn, "lnhrv_dev_pct").get(today)
    sleep = research.series(conn, "sleep_hours").get(today)
    return (hrv is not None and hrv <= -10) or (sleep is not None and sleep < 6)


def today_journal(conn: Any, today: date) -> dict:
    """The questions for ``today`` with any answers already given.

    Returns:
        ``{"date", "questions", "regimen", "proposals"}``. ``answer`` is None until
        answered, which is different from "no".
    """
    yesterday = today - timedelta(days=1)
    row = conn.execute(
        "SELECT energy_1_10, illness_flag, muscle_soreness, travel_flag, notes "
        "FROM daily_checkin WHERE date = ?",
        [today],
    ).fetchone() or (None, None, None, None, None)
    energy, sick, soreness, travel, notes = row
    answers = dict(
        conn.execute("SELECT key, value FROM journal_answer WHERE date = ?", [today]).fetchall()
    )
    exceptions = [
        {"name": n, "kind": k, "about_date": d.isoformat()}
        for d, n, k in conn.execute(
            "SELECT about_date, name, kind FROM medication_exception "
            "WHERE about_date IN (?, ?) ORDER BY 1, 2",
            [yesterday, today],
        ).fetchall()
    ]
    questions: list[dict] = [
        {"key": "energy", "answer": energy},
        {"key": "sick", "answer": sick},
        {"key": "meds", "answer": answers.get("meds_different"), "exceptions": exceptions},
    ]

    # Pain goes on the session's own date, which also answers the after-session nudge.
    pain_date = yesterday if _trained_on(conn, yesterday) else today
    if pain_date == yesterday or recent_pain(conn, today):
        stored = conn.execute(
            "SELECT joint_pain_by_region_json FROM daily_checkin WHERE date = ?", [pain_date]
        ).fetchone()
        questions.append(
            {
                "key": "pain",
                "answer": _as_dict(stored[0]) if stored and stored[0] is not None else None,
                "date": pain_date.isoformat(),
            }
        )
    if muscles := _trained_muscles(conn, today):
        questions.append(
            {
                "key": "soreness",
                "answer": None if soreness is None else _as_dict(soreness),
                "muscles": muscles,
            }
        )
    meds = regimen(conn, today)
    since = (today - timedelta(days=SIDE_EFFECT_WINDOW_DAYS)).isoformat()
    changed = [m["name"] for m in meds if m["started"] and m["started"] >= since]
    if changed:
        questions.append(
            {"key": "side_effects", "answer": answers.get("side_effects"), "about": changed}
        )
    for key, text in conn.execute(
        "SELECT key, text FROM journal_question WHERE status = 'approved' "
        "AND ? BETWEEN start_date AND end_date ORDER BY created_at LIMIT ?",
        [today, MAX_LAB_QUESTIONS],
    ).fetchall():
        questions.append({"key": key, "answer": answers.get(key), "text": text})

    proposals = [
        {"key": k, "text": t, "purpose": p, "end_date": e.isoformat()}
        for k, t, p, e in conn.execute(
            "SELECT key, text, purpose, end_date FROM journal_question "
            "WHERE status = 'proposed' AND end_date >= ? ORDER BY created_at",
            [today],
        ).fetchall()
    ]
    return {
        "date": today.isoformat(),
        "questions": questions[:MAX_QUESTIONS],
        "regimen": meds,
        "proposals": proposals,
        "travel": travel,
        "notes": notes,
    }


def question_history(conn: Any) -> list[dict]:
    """Every lab question with how often it was answered and how often yes."""
    rows = conn.execute(
        "SELECT q.key, q.text, q.purpose, q.start_date, q.end_date, q.status, "
        "COUNT(a.date), COUNT(a.date) FILTER (WHERE a.value = 1) "
        "FROM journal_question q LEFT JOIN journal_answer a ON a.key = q.key "
        "GROUP BY ALL ORDER BY q.start_date, q.key"
    ).fetchall()
    cols = ("key", "text", "purpose", "start_date", "end_date", "status", "days", "yes")
    return [dict(zip(cols, row, strict=True)) for row in rows]


def save_answer(conn: Any, today: date, key: str, value: float) -> None:
    conn.execute(
        "INSERT INTO journal_answer (date, key, value) VALUES (?, ?, ?) "
        "ON CONFLICT (date, key) DO UPDATE SET value = EXCLUDED.value, answered_at = now()",
        [today, key, value],
    )


def save_medications(conn: Any, today: date, exceptions: list[tuple[str, str, date]]) -> None:
    """Replace the exceptions for yesterday and today, and record that meds were answered.

    Args:
        conn: Writable connection.
        today: The morning being answered.
        exceptions: ``(medication name, kind, day it happened)``. Empty means nothing differed.

    Raises:
        ValueError: If a name is not in the regimen, or a day is not yesterday or today.
    """
    yesterday = today - timedelta(days=1)
    doses = {m["name"]: m["dose"] for day in (yesterday, today) for m in regimen(conn, day)}
    for name, _, day in exceptions:
        if name not in doses:
            raise ValueError(f"{name!r} is not on the medication list")
        if day not in (yesterday, today):
            raise ValueError(f"{day} is neither yesterday nor today")
    conn.execute("DELETE FROM medication_exception WHERE about_date IN (?, ?)", [yesterday, today])
    for name, kind, day in exceptions:
        conn.execute(
            "INSERT INTO medication_exception (about_date, name, kind, dose) VALUES (?, ?, ?, ?)",
            [day, name, kind, doses[name]],
        )
    save_answer(conn, today, "meds_different", float(bool(exceptions)))
    # The HR-zone and kcal gates read this column on the day the drug was taken.
    taken = {day for name, kind, day in exceptions if "propranolol" in name.lower()}
    for day in (yesterday, today):
        conn.execute(
            "INSERT INTO daily_checkin (date, propranolol_taken) VALUES (?, ?) "
            "ON CONFLICT (date) DO UPDATE SET propranolol_taken = EXCLUDED.propranolol_taken",
            [day, day in taken],
        )


def pain_lines(conn: Any, today: date) -> list[str]:
    """Planner-context lines for every joint reported in the pain window."""
    lines = []
    for region, (level, day) in sorted(recent_pain(conn, today).items()):
        action = (
            "lifts that load it are excluded"
            if level >= PAIN_SWAP_LEVEL
            else "a twinge: keep its lifts controlled, no load jumps"
        )
        lines.append(f"- {region.replace('_', ' ')} {level}/3 on {day}: {action}.")
    return ["", "## JOINT PAIN (journal)", *lines] if lines else []
