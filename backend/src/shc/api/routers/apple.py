from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import APIKeyHeader

from shc.config import settings
from shc.db.schema import write_ctx
from shc.ingest.apple import _store_hae

log = logging.getLogger(__name__)

_LOCAL_TZ = ZoneInfo("America/Los_Angeles")

router = APIRouter(tags=["apple"])

_key_header = APIKeyHeader(name="X-SHC-Key", auto_error=False)


_SHORTCUTS_DATE_FMTS = [
    "%B %d, %Y at %I:%M %p",  # May 10, 2026 at 9:17 PM
    "%B %d, %Y at %I:%M:%S %p",  # May 10, 2026 at 9:17:00 PM
    "%Y-%m-%dT%H:%M:%S%z",  # ISO 8601 with tz
    "%Y-%m-%dT%H:%M:%S",  # ISO 8601 no tz
    "%Y-%m-%d %H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
]


def _parse_ts(raw: str) -> str:
    """Parse whatever date string Shortcuts sends → ISO 8601 for DuckDB."""
    for fmt in _SHORTCUTS_DATE_FMTS:
        try:
            dt = datetime.strptime(raw.strip(), fmt)
            if dt.tzinfo is None:
                # Shortcuts sends local iPhone time (PDT/PST), not UTC.
                dt = dt.replace(tzinfo=_LOCAL_TZ)
            return dt.isoformat()
        except ValueError:
            continue
    log.warning("unparseable date %r — using now()", raw)
    return datetime.now(UTC).isoformat()


def _require_key(key: Annotated[str | None, Depends(_key_header)]) -> None:
    """Reject requests that don't carry the configured webhook key."""
    if not settings.apple_webhook_key:
        raise HTTPException(status_code=503, detail="apple_webhook_key not configured")
    if key != settings.apple_webhook_key:
        raise HTTPException(status_code=401, detail="invalid key")


@router.post("/apple/hae", dependencies=[Depends(_require_key)])
async def apple_hae_webhook(request: Request) -> dict[str, Any]:
    """Receive a Health Auto Export JSON payload and upsert into measurements.

    Health Auto Export → Settings → Automations → add REST API export →
    set URL to http://<tailscale-host>:8000/api/apple/hae, add header
    X-SHC-Key: <apple_webhook_key>.

    Payload shape (HAE default):
        {"data": {"Heart Rate Variability": [{"date": "...", "qty": 45.2, "units": "ms"}]}}
    """
    try:
        data = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc

    content_hash = hashlib.sha256(await request.body()).hexdigest()[:16]

    try:
        await _store_hae(data, content_hash)
    except Exception as exc:
        log.exception("HAE webhook ingest failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    metrics = data.get("data", {})
    metric_count = len(metrics) if isinstance(metrics, dict) else 0
    sample_count = (
        sum(len(v) for v in metrics.values() if isinstance(v, list))
        if isinstance(metrics, dict)
        else 0
    )
    log.info("HAE webhook: %d metrics, %d samples", metric_count, sample_count)
    return {"ok": True, "metrics": metric_count, "samples": sample_count}


# Shortcut key → db metric name + SI unit
# Unit-neutral metrics (bpm, %, kcal, count, min) are the same regardless of locale.
_SHORTCUT_UNITS: dict[str, tuple[str, str]] = {
    # Core vitals
    "hrv_sdnn": ("hrv_sdnn", "ms"),
    "resting_heart_rate": ("resting_heart_rate", "bpm"),
    "heart_rate": ("heart_rate", "bpm"),
    "spo2_pct": ("spo2_pct", "%"),
    "respiratory_rate": ("respiratory_rate", "bpm"),
    "bp_systolic": ("bp_systolic", "mmHg"),
    "bp_diastolic": ("bp_diastolic", "mmHg"),
    "physical_effort": ("physical_effort", "kcal/hr·kg"),
    "time_in_daylight_min": ("time_in_daylight_min", "min"),
    "walking_steadiness_pct": ("walking_steadiness_pct", "%"),
    "six_min_walk_test_m": ("six_min_walk_test_m", "m"),
    "height_cm": ("height_cm", "cm"),
    # Cardio / recovery
    "walking_heart_rate_avg": ("walking_heart_rate_avg", "bpm"),
    # Activity (unit-neutral)
    "step_count": ("step_count", "count"),
    "flights_climbed": ("flights_climbed", "count"),
    "active_energy_kcal": ("active_energy_kcal", "kcal"),
    "basal_energy_kcal": ("basal_energy_kcal", "kcal"),
    "exercise_time_min": ("exercise_time_min", "min"),
    "stand_time_min": ("stand_time_min", "min"),
    # Gait — unit-neutral percentages
    "walking_asymmetry_pct": ("walking_asymmetry_pct", "%"),
    "walking_double_support_pct": ("walking_double_support_pct", "%"),
    # Body composition — unit-neutral
    "body_mass_index": ("body_mass_index", "kg/m²"),
    "body_fat_pct": ("body_fat_pct", "%"),
    # Environment / mindfulness — unit-neutral
    "env_audio_dbspl": ("env_audio_dbspl", "dBASPL"),
    "headphone_audio_dbspl": ("headphone_audio_dbspl", "dBASPL"),
    "mindful_min": ("mindful_min", "min"),
    # Diet
    "dietary_energy_kcal": ("dietary_energy_kcal", "kcal"),
    "dietary_protein_g": ("dietary_protein_g", "g"),
    "dietary_carbs_g": ("dietary_carbs_g", "g"),
    "dietary_fat_g": ("dietary_fat_g", "g"),
    "dietary_fiber_g": ("dietary_fiber_g", "g"),
    "dietary_water_ml": ("dietary_water_ml", "mL"),
}

# Imperial keys Shortcuts sends on a US-locale iPhone → convert to SI for DB consistency
# DB always stores SI (matches XML importer). Display layer converts back to imperial.
_IMPERIAL_TO_SI: dict[str, tuple[str, str, float]] = {
    # shortcut key → (db metric, db unit, multiplier)
    "lean_body_mass_lb": ("lean_body_mass_kg", "kg", 0.453592),
    "distance_walking_mi": ("distance_walking_km", "km", 1.60934),
    "walking_speed_mph": ("walking_speed_m_s", "m/s", 0.44704),
    "walking_step_length_in": ("walking_step_length_m", "m", 0.0254),
    "stair_ascent_speed_fps": ("stair_ascent_speed_m_s", "m/s", 0.3048),
    "stair_descent_speed_fps": ("stair_descent_speed_m_s", "m/s", 0.3048),
    # Wrist temp: Shortcuts sends delta °F → store as delta °C (delta, so just multiply)
    "wrist_temp_delta_f": ("wrist_temp_delta_c", "°C", 0.5556),
}

# Same 0-1-fraction quirk as ingest/apple.py's HAE path and apple_xml.py's
# XML importer — Shortcuts' Health actions surface the raw HealthKit
# percentUnit value, not a 0-100 display percentage. Not the gait percentages:
# since 2026-11-11 the Shortcut sends those as 0-100 (double support arrived as
# ~30, stored as ~3000); migration 0137 rescaled the rows stored that way.
_SHORTCUT_PCT_FRACTION_METRICS = {
    "spo2_pct",
    "walking_steadiness_pct",
    "body_fat_pct",
}


@router.post("/apple/shortcut", dependencies=[Depends(_require_key)])
async def apple_shortcut_webhook(request: Request) -> dict[str, Any]:
    """Receive a flat metric payload from an Apple Shortcut and upsert into measurements.

    Payload shape:
        {
          "date": "2026-05-10T06:00:00-07:00",   // optional, defaults to now (UTC)
          "metrics": {
            "hrv_sdnn": 45.2,
            "resting_heart_rate": 58,
            "step_count": 8432,
            "active_energy_kcal": 520
          }
        }

    In the Shortcut, build a Dictionary action with a nested "metrics" Dictionary,
    then POST via "Get Contents of URL" with header X-SHC-Key.
    """
    try:
        data = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON: {exc}") from exc
    try:
        return await _store_shortcut(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


async def ingest_shortcut_inbox(inbox: Path) -> int:
    """Ingest Shortcut payload files dropped in an iCloud folder.

    The phone saves one JSON file per day; the Mac picks them up whenever it is
    awake. Good files move to ``processed/``, bad ones to ``failed/``.

    Returns:
        Number of files ingested.
    """
    if not inbox.is_dir():
        return 0
    placeholders = list(inbox.glob(".*.json.icloud"))
    if placeholders:
        log.warning("shortcut inbox: %d files not yet downloaded from iCloud", len(placeholders))
    done = 0
    for path in sorted(inbox.glob("*.json")):
        try:
            result = await _store_shortcut(json.loads(path.read_bytes()))
        except OSError as exc:
            # Unreadable is not bad: iCloud may not have downloaded it yet.
            log.error("shortcut inbox: %s unreadable (%s), will retry", path.name, exc)
            continue
        except ValueError as exc:
            log.error("shortcut inbox: %s failed (%s), moved to failed/", path.name, exc)
            _archive(path, inbox / "failed")
            continue
        log.info("shortcut inbox: %s → %s", path.name, result)
        _archive(path, inbox / "processed")
        done += 1
    return done


def _archive(path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(exist_ok=True)
    path.replace(dest_dir / path.name)


async def _store_shortcut(data: Any) -> dict[str, Any]:
    """Upsert one Shortcut payload into measurements; ValueError if it has no metrics."""
    if not isinstance(data, dict):
        raise ValueError(f"payload is not an object: {type(data).__name__}")

    # Shortcuts wraps things unpredictably — unwrap until we find the metrics dict.
    # Shape A (ideal):  {"date": "...", "metrics": {hrv_sdnn: 45, ...}}
    # Shape B (nested): {"metrics": {"date": "...", "metrics": {hrv_sdnn: 45, ...}}}
    # Shape C (flat):   {hrv_sdnn: 45, "date": "...", ...}
    now_iso = datetime.now(UTC).isoformat()
    inner = data.get("metrics", data)
    if isinstance(inner, dict) and "metrics" in inner:
        # Shape B — one extra nesting level
        ts_raw: str = _parse_ts(str(inner.get("date") or now_iso))
        metrics: dict = inner.get("metrics", {})
    elif isinstance(inner, dict):
        raw_date = data.get("date") or inner.get("date") or now_iso
        ts_raw = _parse_ts(str(raw_date))
        metrics = {k: v for k, v in inner.items() if k != "date"}
    else:
        raise ValueError(f"could not find metrics in payload: {data}")

    if not metrics:
        raise ValueError("metrics dict is empty")

    inserted = 0
    skipped: list[str] = []

    async with write_ctx() as conn:
        for shortcut_key, value in metrics.items():
            try:
                val = float(value)
            except (TypeError, ValueError):
                skipped.append(shortcut_key)
                continue

            if shortcut_key in _IMPERIAL_TO_SI:
                db_metric, db_unit, multiplier = _IMPERIAL_TO_SI[shortcut_key]
                val = round(val * multiplier, 4)
            elif shortcut_key in _SHORTCUT_UNITS:
                db_metric, db_unit = _SHORTCUT_UNITS[shortcut_key]
                if db_metric in _SHORTCUT_PCT_FRACTION_METRICS and db_unit == "%":
                    val = round(val * 100, 4)
            else:
                skipped.append(shortcut_key)
                continue

            # Mindful sessions: Shortcuts returns duration in seconds, store as minutes
            if db_metric == "mindful_min" and val > 300:
                val = round(val / 60, 2)

            ext_id = f"shortcut:{db_metric}:{ts_raw}"
            row_hash = hashlib.sha256(f"{db_metric}{ts_raw}{val}".encode()).hexdigest()[:16]
            conn.execute(
                """
                INSERT INTO measurements
                    (source, metric, ts, value_num, unit, external_id, content_hash)
                VALUES ('apple_health', $metric, $ts, $value, $unit, $ext_id, $hash)
                ON CONFLICT (source, metric, ts, external_id) DO NOTHING
                """,
                {
                    "metric": db_metric,
                    "ts": ts_raw,
                    "value": val,
                    "unit": db_unit,
                    "ext_id": ext_id,
                    "hash": row_hash,
                },
            )
            inserted += 1

    log.info("Shortcut webhook: %d inserted, %d skipped (%s)", inserted, len(skipped), skipped)
    return {"ok": True, "inserted": inserted, "skipped": skipped}
