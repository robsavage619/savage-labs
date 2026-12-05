"""Mesocycle volume-landmark guards."""

from __future__ import annotations

# --- Undertrained-landmark floor (2026-08-08) --------------------------------


def _seed_targets(conn, muscle, pop, personal, meso_id="m1"):
    conn.execute("DELETE FROM muscle_volume_targets WHERE muscle_group = ?", [muscle])
    conn.execute(
        "INSERT INTO muscle_volume_targets "
        "(muscle_group, mev_sets, mav_sets, mrv_sets, mesocycle_id, mv_sets, tier) "
        "VALUES (?, ?, ?, ?, '', 2, 'grow')",
        [muscle, *pop],
    )
    conn.execute(
        "INSERT INTO muscle_volume_targets "
        "(muscle_group, mev_sets, mav_sets, mrv_sets, mesocycle_id, mv_sets, tier) "
        "VALUES (?, ?, ?, ?, ?, 2, 'grow')",
        [muscle, *personal, meso_id],
    )


def test_fitted_mrv_at_exactly_half_population_is_floored(conn) -> None:
    """The guard used `<`, so a fit landing EXACTLY on half slipped through.

    Live quads sat at fitted MRV 10 against a population 20: `10 < 10` is False,
    so the muscle kept a personal CEILING of 10 while its curated brief asks for
    12-18. The boundary case is the common one because the fit is percentile-based.
    """
    from shc.training.mesocycle import volume_targets

    _seed_targets(conn, "quads", pop=(8, 14, 20), personal=(8, 9, 10))
    vt = volume_targets(conn, meso_id="m1")["quads"]
    assert vt.source == "personal_floored"
    assert vt.mrv >= 20


def test_block_starts_at_mev_not_at_the_curated_dose_range(conn) -> None:
    """The curated brief (abs 12-20) is the range a block climbs INTO, not where
    it starts. Lifting MEV to the brief put five grow muscles at 12 — more than
    is delivered — so they sat "below MEV" permanently and never ramped."""
    from shc.training.mesocycle import volume_targets

    low = conn.execute(
        "SELECT weekly_sets_low FROM muscle_development WHERE muscle = 'abs'"
    ).fetchone()
    assert low and low[0] >= 12, "fixture drift: abs brief no longer asks 12+"
    _seed_targets(conn, "abs", pop=(6, 12, 20), personal=(6, 13, 20))
    vt = volume_targets(conn, meso_id="m1")["abs"]
    assert vt.mev == 6
    assert vt.mrv == 20


def test_block_refit_keeps_the_maintenance_dose_rob_set(conn) -> None:
    """A block's fitted row writes MEV/MAV/MRV only, so its mv_sets is NULL.

    That NULL read as MV 2 and replaced the dose Rob set on the default row
    (abs 4, lats 3) every time a new block refit the landmarks.
    """
    from shc.training.mesocycle import volume_targets

    conn.execute("DELETE FROM muscle_volume_targets WHERE muscle_group = 'abs'")
    conn.execute(
        "INSERT INTO muscle_volume_targets "
        "(muscle_group, mev_sets, mav_sets, mrv_sets, mesocycle_id, mv_sets, tier) "
        "VALUES ('abs', 6, 12, 20, '', 4, 'maintain')"
    )
    conn.execute(
        "INSERT INTO muscle_volume_targets "
        "(muscle_group, mev_sets, mav_sets, mrv_sets, mesocycle_id) "
        "VALUES ('abs', 6, 13, 20, 'm1')"
    )
    vt = volume_targets(conn, meso_id="m1")["abs"]
    assert vt.source == "personal"
    assert (vt.mv, vt.tier) == (4, "maintain")


def test_healthy_fit_is_left_alone(conn) -> None:
    """The floor must not overwrite a genuine personal fit."""
    from shc.training.mesocycle import volume_targets

    _seed_targets(conn, "biceps", pop=(8, 14, 20), personal=(12, 16, 20))
    vt = volume_targets(conn, meso_id="m1")["biceps"]
    assert vt.source == "personal"
    assert (vt.mev, vt.mrv) == (12, 20)


# --- Maintenance delivery report (2026-09-04) --------------------------------
#
# A maintain-tier muscle can read "at MV — hold" in the volume table while
# getting zero direct work, because that table shows the CREDITED total and
# compound spillover counts toward the ceiling without satisfying the floor.
# Measured live: hamstrings showed 6.0 credited sets and "at MV — hold" against
# ZERO direct sets for three straight weeks. This report is what makes that
# visible; without it nothing in the context could distinguish the two.


def _row_for(lines, muscle):
    """The one table row for `muscle` — migrations seed other maintain muscles too."""
    return next(ln for ln in lines if ln.startswith(f"| {muscle} "))


def _seed_maintain(conn, muscle="triceps", mv=2):
    conn.execute("DELETE FROM muscle_volume_targets WHERE muscle_group = ?", [muscle])
    conn.execute(
        "INSERT INTO muscle_volume_targets "
        "(muscle_group, mev_sets, mav_sets, mrv_sets, mesocycle_id, mv_sets, tier) "
        "VALUES (?, 12, 16, 22, '', ?, 'maintain')",
        [muscle, mv],
    )


def _direct_sets(seed, day, n, exercise="Overhead Triceps Extension (Cable)"):
    seed.workout(day, exercise, [(40.0, 10)] * n)


def test_maintenance_delivery_flags_a_muscle_at_zero(conn, seed) -> None:
    from datetime import date, timedelta

    from shc.training.mesocycle import _maintenance_delivery_block, volume_targets

    _seed_maintain(conn)
    # Deliberately no direct triceps work at all.
    seed.workout(date.today() - timedelta(days=3), "Bench Press (Barbell)", [(60.0, 8)] * 4)
    row = _row_for(_maintenance_delivery_block(conn, volume_targets(conn, "m1")), "triceps")
    assert "detraining, not maintaining" in row


def test_maintenance_delivery_reports_holding_when_mv_is_met(conn, seed) -> None:
    from datetime import date, timedelta

    from shc.training.mesocycle import _maintenance_delivery_block, volume_targets

    _seed_maintain(conn)
    monday = date.today() - timedelta(days=date.today().weekday())
    # 2 direct sets in each of the three CLOSED weeks; nothing yet this week.
    for wk in (1, 2, 3):
        _direct_sets(seed, monday - timedelta(weeks=wk, days=-1), 2)
    row = _row_for(_maintenance_delivery_block(conn, volume_targets(conn, "m1")), "triceps")
    assert "holding" in row, row
    assert "detraining" not in row


def test_maintenance_delivery_ignores_grow_tier_muscles(conn, seed) -> None:
    from shc.training.mesocycle import _maintenance_delivery_block, volume_targets

    conn.execute("UPDATE muscle_volume_targets SET tier = 'grow'")
    assert _maintenance_delivery_block(conn, volume_targets(conn, "m1")) == []
