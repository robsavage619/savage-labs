"""Mesocycle volume-landmark guards."""

from __future__ import annotations

# --- Weekly set ranges come from the default rows only (2026-12-23) ----------


def test_an_old_fitted_row_never_sets_a_target(conn) -> None:
    """Fitted ranges were percentiles of Rob's usual volume, so they are ignored.

    Rows written by earlier builds are still in the table, keyed to a block, and
    the default row's maintenance dose and tier have to survive them.
    """
    from shc.training.autoregulation import _weekly_deload_context
    from shc.training.mesocycle import ensure_active_mesocycle

    meso_id = ensure_active_mesocycle(conn).id
    conn.execute("DELETE FROM muscle_volume_targets WHERE muscle_group = 'triceps'")
    conn.execute(
        "INSERT INTO muscle_volume_targets "
        "(muscle_group, mev_sets, mav_sets, mrv_sets, mesocycle_id, mv_sets, tier) "
        "VALUES ('triceps', 6, 12, 18, '', 4, 'maintain'), "
        "('triceps', 9, 13, 14, ?, NULL, NULL)",
        [meso_id],
    )
    vt = _weekly_deload_context(conn)[1]["triceps"]
    assert (vt.mev, vt.mav, vt.mrv) == (6, 12, 18)
    assert (vt.mv, vt.tier, vt.source) == (4, "maintain", "population")


def test_block_starts_at_mev_not_at_the_curated_dose_range(conn) -> None:
    """The curated brief (abs 12-20) is the range a block climbs INTO, not where
    it starts. Lifting MEV to the brief put five grow muscles at 12 — more than
    is delivered — so they sat "below MEV" permanently and never ramped."""
    from shc.training.mesocycle import volume_targets

    low = conn.execute(
        "SELECT weekly_sets_low FROM muscle_development WHERE muscle = 'abs'"
    ).fetchone()
    assert low and low[0] >= 12, "fixture drift: abs brief no longer asks 12+"
    vt = volume_targets(conn)["abs"]
    assert vt.mev == 6
    assert vt.mrv == 20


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
    row = _row_for(_maintenance_delivery_block(conn, volume_targets(conn)), "triceps")
    assert "detraining, not maintaining" in row


def test_maintenance_delivery_reports_holding_when_mv_is_met(conn, seed) -> None:
    from datetime import date, timedelta

    from shc.training.mesocycle import _maintenance_delivery_block, volume_targets

    _seed_maintain(conn)
    monday = date.today() - timedelta(days=date.today().weekday())
    # 2 direct sets in each of the three CLOSED weeks; nothing yet this week.
    for wk in (1, 2, 3):
        _direct_sets(seed, monday - timedelta(weeks=wk, days=-1), 2)
    row = _row_for(_maintenance_delivery_block(conn, volume_targets(conn)), "triceps")
    assert "holding" in row, row
    assert "detraining" not in row


def test_maintenance_delivery_ignores_grow_tier_muscles(conn, seed) -> None:
    from shc.training.mesocycle import _maintenance_delivery_block, volume_targets

    conn.execute("UPDATE muscle_volume_targets SET tier = 'grow'")
    assert _maintenance_delivery_block(conn, volume_targets(conn)) == []
