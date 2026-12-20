"""Warm-up prescriptions must survive the export to Hevy, not just the set count."""

from __future__ import annotations

import pytest

from shc.ingest.hevy import _plan_to_hevy_exercises

TEMPLATES = [
    ("t-bike", "Recumbent Bike"),
    ("t-lp", "Leg Press (Machine)"),
    ("t-ht", "Hip Thrust (Barbell)"),
]


def _export(warmup: list[dict]) -> list[dict]:
    return _plan_to_hevy_exercises({"warmup": warmup, "blocks": []}, TEMPLATES)


def test_dec_20_fixture_keeps_all_four_warmup_sets() -> None:
    out = _export(
        [
            {"name": "Recumbent Bike", "sets": 1, "reps": "5 min easy"},
            {"name": "Leg Press (Machine)", "sets": 2, "reps": "10 at 135 then 6 at 315 lb"},
            {"name": "Hip Thrust (Barbell)", "sets": 1, "reps": "8 at 135 lb"},
        ]
    )
    bike, press, thrust = (e["sets"] for e in out)
    assert [s["duration_seconds"] for s in bike] == [300]
    assert out[0]["notes"] == "5 min easy"
    assert [(s["reps"], round(s["weight_kg"], 1)) for s in press] == [(10, 61.2), (6, 142.9)]
    assert [(s["reps"], round(s["weight_kg"], 1)) for s in thrust] == [(8, 61.2)]
    assert sum(len(e["sets"]) for e in out) == 4
    assert all(s["type"] == "warmup" for e in out for s in e["sets"])


@pytest.mark.parametrize(
    ("reps", "key", "value"),
    [("90 sec", "duration_seconds", 90), ("10", "reps", 10), (12, "reps", 12)],
)
def test_simple_formats(reps: str | int, key: str, value: int) -> None:
    (s,) = _export([{"name": "Recumbent Bike", "sets": 1, "reps": reps}])[0]["sets"]
    assert s[key] == value


def test_rep_range_is_kept_as_a_range() -> None:
    (s,) = _export([{"name": "Recumbent Bike", "sets": 1, "reps": "8-12"}])[0]["sets"]
    assert s["rep_range"] == {"start": 8, "end": 12}


def test_unparseable_instruction_is_kept_verbatim_in_notes() -> None:
    ex = _export(
        [{"name": "Recumbent Bike", "sets": 1, "reps": "Light mobility until comfortable"}]
    )[0]
    assert "Light mobility until comfortable" in ex["notes"]
    assert ex["sets"][0]["reps"] is None


def test_explicit_duration_field_still_works_and_missing_warmup_is_fine() -> None:
    (s,) = _export([{"name": "Recumbent Bike", "duration_sec": 120}])[0]["sets"]
    assert s["duration_seconds"] == 120
    assert _export([]) == []
