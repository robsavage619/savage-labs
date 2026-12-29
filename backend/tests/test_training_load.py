from __future__ import annotations

from datetime import date, datetime, timedelta

from shc.metrics import _checkin, _recovery, _training_load


def ago(today: date, n: int) -> date:
    return today - timedelta(days=n)


def test_empty_defaults(conn, today: date) -> None:
    m = _training_load(conn, today)
    assert m.acwr is None
    assert m.days_since_legs == 99
    assert m.days_since_push == 99
    assert m.days_since_pull == 99
    assert m.push_pull_ratio_28d is None


def test_acwr_high_when_recent_load_spikes(conn, seed, today: date) -> None:
    # composite_load = hevy_volume_kg / 5000 (no WHOOP strain seeded).
    # >=7 nonzero chronic days (metrics._ACWR_MIN_CHRONIC_DAYS) so the ratio is
    # scoreable — a single chronic bout is now treated as too thin to trust.
    for n in (25, 22, 20, 18, 16, 14, 12):
        seed.workout(ago(today, n), "Bench Press (Barbell)", [(50, 10)])  # vol 500 each
    seed.workout(ago(today, 2), "Bench Press (Barbell)", [(200, 50)])  # vol 10000
    m = _training_load(conn, today)
    assert m.acwr is not None
    assert m.acwr > 1.5  # acute window carries the spike


def test_acwr_low_when_no_recent_load(conn, seed, today: date) -> None:
    # >=7 nonzero chronic days, no acute activity.
    for n in (25, 22, 20, 18, 16, 14, 12):
        seed.workout(ago(today, n), "Bench Press (Barbell)", [(200, 50)])
    m = _training_load(conn, today)
    assert m.acwr is not None
    assert m.acwr < 0.8


def test_acwr_equals_one_under_constant_load(conn, seed, today: date) -> None:
    # Window-exactness guard: equal load every day for 28 days means the 7-day
    # acute mean equals the 21-day chronic mean, so ACWR must be EXACTLY 1.0. The
    # prior off-by-one (acute >= today-7 → 8 day-slots / 7) made this read ~1.14.
    for n in range(28):
        seed.workout(ago(today, n), "Bench Press (Barbell)", [(100, 10)])
    m = _training_load(conn, today)
    assert m.acwr == 1.0


def test_acwr_excludes_day_seven_from_acute(conn, seed, today: date) -> None:
    # A bout exactly 7 days ago belongs to the CHRONIC window now, not the acute
    # one. With acute load = 0 the ratio is 0 (or near-0), never elevated. Six
    # more chronic-window bouts satisfy the >=7-nonzero-day floor while keeping
    # the acute window (days 0-6) empty, so day-7's boundary placement is still
    # the thing under test.
    for n in (7, 8, 9, 10, 11, 12, 13):
        seed.workout(ago(today, n), "Bench Press (Barbell)", [(200, 50)])
    m = _training_load(conn, today)
    assert m.acwr is not None
    assert m.acwr < 0.2  # day-7 load is chronic; acute window is empty


def test_days_since_muscle_groups(conn, seed, today: date) -> None:
    seed.workout(ago(today, 1), "Bench Press (Barbell)", [(80, 8)])  # push
    seed.workout(ago(today, 5), "Bent Over Row (Barbell)", [(80, 8)])  # pull
    m = _training_load(conn, today)
    assert m.days_since_push == 1
    assert m.days_since_pull == 5
    assert m.days_since_legs == 99  # never trained


def test_push_pull_ratio(conn, seed, today: date) -> None:
    seed.workout(
        ago(today, 3), "Bench Press (Barbell)", [(80, 8), (80, 8), (80, 8), (80, 8)]
    )  # 4 push sets
    seed.workout(ago(today, 4), "Bent Over Row (Barbell)", [(80, 8), (80, 8)])  # 2 pull sets
    m = _training_load(conn, today)
    assert m.push_sets_28d == 4
    assert m.pull_sets_28d == 2
    assert m.push_pull_ratio_28d == 2.0


def test_pickleball_has_own_clock_not_legs(conn, seed, today: date) -> None:
    """Pickleball is conditioning — it must NOT reset the legs lifting clock
    (it used to, which rest-gated leg lifting for any weekend court player)."""
    seed.cardio(ago(today, 2), "pickleball", 90)
    m = _training_load(conn, today)
    assert m.days_since_legs == 99  # no leg LIFT on record
    assert m.days_since_pickleball == 2
    assert m.pickleball_min_28d == 90


def test_legs_clock_tracks_lifts_only(conn, seed, today: date) -> None:
    seed.cardio(ago(today, 6), "pickleball", 90)
    seed.workout(ago(today, 1), "Goblet Squat", [(40, 10)])  # legs lift yesterday
    m = _training_load(conn, today)
    assert m.days_since_legs == 1
    assert m.days_since_pickleball == 6


def test_muscle_recovery_locks_a_hard_focused_dose(conn, seed, today: date) -> None:
    """A single exercise delivering >= MEANINGFUL_DOSE_SETS primary sets to one
    muscle at a hard RPE resets that muscle's clock."""
    seed.workout(
        ago(today, 1),
        "Bench Press (Barbell)",
        [(80, 8)] * 5,
        rpe=8.0,
    )
    m = _training_load(conn, today)
    assert "chest" in m.muscle_recovery
    assert m.muscle_recovery["chest"]["days_since_dose"] == 1
    assert m.muscle_recovery["chest"]["last_rpe"] == 8.0
    assert m.muscle_recovery["chest"]["last_dose_sets"] == 5


def test_distributed_full_upper_session_locks_no_muscle(conn, seed, today: date) -> None:
    """The collapse-to-glutes regression: a full-upper session spreads 3 sets
    across six different primary muscles — none reach MEANINGFUL_DOSE_SETS,
    so muscle_recovery must be empty (nothing locks the next day)."""
    exercises = [
        "Bench Press (Barbell)",  # chest
        "Bent Over Row (Barbell)",  # lats
        "Hammerstrength Shoulder Press",  # front_delts (verified below)
        "Lateral Raise (Dumbbell)",  # side_delts
        "Triceps Rope Pushdown",  # triceps
        "Hammer Curl (Dumbbell)",  # biceps
    ]
    for ex in exercises:
        seed.workout(ago(today, 1), ex, [(40, 10)] * 3, rpe=7.0)
    m = _training_load(conn, today)
    assert m.muscle_recovery == {}


def test_sub_threshold_dose_does_not_reset_the_clock(conn, seed, today: date) -> None:
    """A 3-set touch (below MEANINGFUL_DOSE_SETS) must not reset the clock —
    only the earlier, real 5-set dose counts."""
    seed.workout(ago(today, 4), "Bench Press (Barbell)", [(80, 8)] * 5, rpe=8.0)
    seed.workout(ago(today, 1), "Bench Press (Barbell)", [(80, 8)] * 3, rpe=8.0)
    m = _training_load(conn, today)
    assert m.muscle_recovery["chest"]["days_since_dose"] == 4
    assert m.muscle_recovery["chest"]["last_dose_sets"] == 5


def test_arm_acwr_resistance_and_conditioning_are_independent(conn, seed, today: date) -> None:
    """Resistance (Hevy tonnes, idx 3) and conditioning (WHOOP strain, idx 2) are
    independent ACWR streams — a spike in one must not move the other."""
    import uuid
    from datetime import datetime

    def _whoop(days_ago: int, strain: float) -> None:
        wid = str(uuid.uuid4())
        started = datetime.combine(ago(today, days_ago), datetime.min.time())
        conn.execute(
            "INSERT INTO workouts (id, source, started_at, kind, strain, content_hash) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [wid, "whoop", started, "running", strain, wid],
        )

    # Chronic conditioning baseline: >=7 nonzero chronic days (the new
    # metrics._ACWR_MIN_CHRONIC_DAYS floor), low strain throughout.
    for n in (15, 14, 13, 12, 11, 10, 9):
        _whoop(n, 5.0)
    # Acute conditioning spike: high strain 3 days ago.
    _whoop(3, 18.5)

    # Hevy lifting only in the chronic window (also >=7 nonzero days); no acute
    # Hevy load.
    for n in (15, 14, 13, 12, 11, 10, 9):
        seed.workout(ago(today, n), "Bench Press (Barbell)", [(80, 10)] * 5)

    m = _training_load(conn, today)

    # Conditioning arm: recent 18.5 spike > chronic 8.0 baseline → ACWR > 1.
    assert m.conditioning_acwr is not None
    assert m.conditioning_acwr > 1.0, "conditioning spike should raise cond. ACWR"

    # Resistance arm: acute is 0 (no Hevy this week), chronic has the old lift → ACWR < 1.
    assert m.resistance_acwr is not None
    assert m.resistance_acwr < 1.0, "resistance acute should be 0 with no recent lift"


# ── Windowed queries must anchor to `today`, not SQL current_date ─────────────
# The `today` fixture (2026-05-20) is ~30 days before the real wall-clock date,
# so data seeded relative to `today` falls outside any current_date-anchored
# window. These lock in that backtests/recompute see the same numbers as live.


def test_cardio_min_28d_anchors_to_today(conn, seed, today: date) -> None:
    # 10 days before `today` → inside today's 28d window, but well before the
    # real-date 28d window (~30 days later), where it would wrongly read 0.
    seed.cardio(ago(today, 10), "running", 45)
    m = _training_load(conn, today)
    assert m.cardio_min_28d == 45


def test_z2_7d_fallback_anchors_to_today(conn, seed, today: date) -> None:
    # No WHOOP zone data → HR-range fallback. max_hr defaults to 180 → Z2 = 108–126.
    # 3 days before `today` is inside today's 7d window, outside the real-date one.
    seed.cardio(ago(today, 3), "running", 30, avg_hr=115)
    m = _training_load(conn, today)
    assert m.cardio_z2_min_7d == 30


def test_skin_temp_baseline_anchors_to_today(conn, today: date) -> None:
    import uuid

    # 14 nights (>= BASELINE_MIN_N) ending the day before `today`, all inside
    # today's 28d window but before the real-date window.
    for n in range(1, 15):
        rid = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO recovery (id, source, date, skin_temp, content_hash) "
            "VALUES (?, ?, ?, ?, ?)",
            [rid, "whoop", ago(today, n), 33.0, rid],
        )
    m = _recovery(conn, today)
    assert m.skin_temp_baseline_28d == 33.0  # None if window anchored to current_date


def test_body_weight_trend_anchors_to_today(conn, today: date) -> None:
    def _weight(days_ago: int, kg: float) -> None:
        ts = datetime.combine(ago(today, days_ago), datetime.min.time())
        conn.execute(
            "INSERT INTO measurements "
            "(source, metric, ts, value_num, external_id, content_hash) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ["whoop", "body_mass_kg", ts, kg, f"w{days_ago}", f"w{days_ago}"],
        )

    for n in (1, 5):
        _weight(n, 80.0)
    for n in (35, 40):  # prior window: only qualifies if it is anchored to today
        _weight(n, 100.0)
    m = _checkin(conn, today)
    # A current_date anchor (~today+30) would find no weigh-ins in its recent window.
    assert m.body_weight_trend_4wk == -20.0


def test_body_weight_trend_is_unknown_not_flat_when_the_scale_went_quiet(conn, today: date) -> None:
    """One old row used to be compared with itself and reported as exactly 0.0%."""
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, external_id, content_hash) "
        "VALUES ('manual', 'body_mass_kg', ?, 90.0, 'w', 'w')",
        [datetime.combine(ago(today, 45), datetime.min.time())],
    )
    assert _checkin(conn, today).body_weight_trend_4wk is None


def test_body_weight_trend_reads_checkin_weigh_ins(conn, today: date) -> None:
    for n, kg in ((2, 99.0), (9, 97.0), (30, 101.0), (38, 99.0)):
        conn.execute(
            "INSERT INTO daily_checkin (date, body_weight_kg) VALUES (?, ?)", [ago(today, n), kg]
        )
    assert _checkin(conn, today).body_weight_trend_4wk == -2.0


def test_no_chronic_28d_key_survives_in_serialized_daily_state(conn) -> None:
    """chronic_load_28d/conditioning_chronic_28d/resistance_chronic_28d were
    renamed to *_21d — the fields hold a 21-day window (metrics._arm_acwr),
    always did after the 21-day uncoupled fix, and the old names invited a
    future "fix" back toward a real 28-day window that would silently
    re-desync the fitter from the live gate (invariant 1)."""
    from dataclasses import asdict

    from shc.metrics import TrainingLoadMetrics, compute_daily_state

    field_names = {f for f in asdict(TrainingLoadMetrics()) if "chronic" in f}
    assert field_names == {"chronic_load_21d", "resistance_chronic_21d", "conditioning_chronic_21d"}

    state = compute_daily_state(conn)
    load_keys = state["training_load"].keys()
    assert not any(k.endswith("chronic_28d") for k in load_keys), (
        f"a *_chronic_28d key survived in the serialized DailyState: {list(load_keys)}"
    )
    assert "chronic_load_21d" in load_keys
