"""The decision record: facts and reasons built in code before any prose (P3).

The record is the single source for the coach's first screen, the Why-this answers, the report
and the stored revision. A model may choose among the reason codes the record already contains
and write short connective copy; every number, load, date and label is rendered from the record.
A draft that cites a missing fact, introduces a number, claims certainty, or leans on stale
evidence is rejected and the local template renders the same facts instead. No workout is ever
invented as a prose fallback: no valid session renders as unavailable or rest.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from typing import Any

from shc.training import rules as registry
from shc.training.load_mechanics import is_per_hand, set_weight
from shc.training.session_order import Movement, shorten_session

RECORD_VERSION = 1
RULE_VERSION = 1
SHORT_WINDOW_MIN = 30
SESSION_WINDOW_MIN = 75
STALE_FACT_DAYS = 28
FIRST_SCREEN_MAX_WORDS = 90
CONNECTIVE_MAX_WORDS = 25
BANNED = ("certain", "guarantee", "proven", "personal record", " pr ", "diagnos", "cure", "doctor")
OUTCOME_CLAIMS = ("muscle", "lean mass", "body composition", "hypertroph", "gains")
COURT_WORDS = ("court", "match", "pickleball")
INTENSITY_WORDS = ("intens", "hard", "heavy", "grueling", "brutal", "easy", "light", "gentle")
STATUSES = ("eligible", "rest", "unavailable")

REASON_TEXT = {
    "protect_court_slot": "You have a fixed court commitment tomorrow, so lower-body work next to it is a tradeoff the schedule weighs.",
    "hold_benchmark": "{benchmark} stays first so it can be compared with last time.",
    "gate_limit": "Today's recovery gate caps the session at {gate}.",
    "time_window": "You have {minutes} minutes, so the session is sized to fit.",
    "trial_protocol": "An active study ({trial}) needs its lift kept in place.",
    "cut_priority_retention": "In a Performance Cut the aim is holding strength and conditioning.",
    "weekly_volume_owed": "This week still owes work to {regions}.",
}


def _fid(n: int) -> str:
    return f"f{n}"


def fingerprint(obj: Any) -> str:
    """Short stable hash of any JSON-able input, for state and schedule fingerprints."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _facts(
    *,
    phase: str,
    minutes: int,
    minutes_source: str,
    gates: dict[str, Any],
    next_day: dict[str, Any] | None,
    benchmark: str | None,
    opener: str | None,
    trials: list[str],
    owed_regions: list[str],
    volume_rules: list[dict[str, Any]],
    selection_rules: list[dict[str, Any]],
    as_of: str,
    meso: dict[str, Any] | None = None,
    session_day: str | None = None,
    lifts: list[str] | None = None,
    scheduled: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []

    def add(
        kind: str,
        key: str,
        value: Any,
        source: str,
        unit: str | None = None,
        **extra: Any,
    ) -> None:
        f = {"id": _fid(len(facts) + 1), "kind": kind, "key": key, "value": value}
        f |= {"source": source, "as_of": as_of} | ({"unit": unit} if unit else {}) | extra
        facts.append(f)

    add("phase", "phase", phase, "athlete_profile")
    add("schedule", "minutes_available", minutes, minutes_source, "min")
    if session_day:
        add("schedule", "session_day", session_day, "session_rotation")
    per_hand = [n for n in lifts or [] if is_per_hand(n)]
    if per_hand:
        add("load", "per_hand_lifts", per_hand, "load_mechanics")
    sided = [n for n in lifts or [] if set_weight(n) < 1.0]
    if sided:
        add("load", "side_tagged_lifts", sided, "load_mechanics")
    if scheduled:
        add(
            "schedule",
            "scheduled_session",
            scheduled["key"],
            "weekly_schedule",
            region=scheduled["region"],
            court_adjacent=bool(scheduled.get("court_adjacent")),
        )
    if next_day and next_day.get("court_minutes") and next_day.get("court_priority") == "fixed":
        add("schedule", "priority_court_tomorrow", True, "confirmed_availability")
    intensity = gates.get("max_intensity")
    if intensity and intensity != "high":
        add("gate", "max_intensity", intensity, "daily_state_gates")
    for cap in gates.get("caps") or []:
        if cap in registry.CAP_RULES:
            add("gate", "gate_cap", cap, "daily_state_gates")
    if benchmark and opener and benchmark == opener:
        add("benchmark", "benchmark_first", benchmark, "weekly_prescription")
    for slug in trials:
        add("trial", "active_trial", slug, "experiments")
    if owed_regions:
        add("volume", "owed_regions", owed_regions, "weekly_prescription")
    for v in volume_rules:
        extra: dict[str, Any] = {}
        if v.get("landmarks"):
            extra["landmarks"] = v["landmarks"]
        if v.get("scored"):
            extra["scored"] = True
        add(
            "volume",
            "volume_rule",
            v["muscle"],
            "weekly_prescription",
            rule=v["rule"],
            modifiers=v["modifiers"],
            **extra,
        )
    for sel in selection_rules:
        add("selection", "selection_rule", sel["exercise"], "exercise_menu", rule=sel["rule"])
    if meso:
        add(
            "block",
            "mesocycle_plan",
            meso["planned_weeks"],
            "mesocycle",
            week=meso["week"],
            deload=meso["deload"],
        )
    return facts


def _caps(facts: list[dict[str, Any]]) -> list[str]:
    return [f["value"] for f in facts if f["key"] == "gate_cap"]


def _codes(facts: list[dict[str, Any]]) -> list[str]:
    """Volume and selection rule codes the facts carry, branch first, then its adjustments."""
    out: list[str] = []
    for f in facts:
        if f["key"] in ("volume_rule", "selection_rule"):
            out += [f["rule"], *f.get("modifiers", [])]
        if f.get("landmarks"):
            out.append(f"landmarks_{f['landmarks']}")
        if f.get("scored"):
            out += ["scoring_e1rm_estimate", "scoring_trend_bands"]
        if f["key"] == "mesocycle_plan":
            out += ["meso_block_length", "meso_rpe_ramp"]
        if f["key"] == "scheduled_session":
            out += ["schedule_rank_owed_volume", "schedule_rank_stability"]
            if f.get("court_adjacent"):
                out.append("schedule_rank_court_adjacency")
            if any(g["key"] == "active_trial" for g in facts):
                out.append("schedule_rank_trial_coverage")
        if f["key"] == "per_hand_lifts":
            out.append("load_per_hand")
        if f["key"] == "side_tagged_lifts":
            out.append("load_unilateral_half_set")
        if f["key"] == "session_day":
            out.append("session_rotation")
        if f["key"] == "minutes_available" and 0 < f["value"] < SESSION_WINDOW_MIN:
            out.append("session_window")
    return out


def _reasons(facts: list[dict[str, Any]], minutes: int) -> list[dict[str, Any]]:
    by_key: dict[str, list[dict[str, Any]]] = {}
    for f in facts:
        by_key.setdefault(f["key"], []).append(f)

    def ids(key: str) -> list[str]:
        return [f["id"] for f in by_key.get(key, [])]

    out: list[dict[str, Any]] = []
    rules = (
        ("trial_protocol", "active_trial"),
        ("protect_court_slot", "priority_court_tomorrow"),
        ("hold_benchmark", "benchmark_first"),
        ("gate_limit", "max_intensity"),
        ("weekly_volume_owed", "owed_regions"),
    )
    for code, key in rules:
        if ids(key):
            fact_ids = ids(key) + (ids("gate_cap") if code == "gate_limit" else [])
            out.append({"code": code, "fact_ids": fact_ids})
    if 0 < minutes < registry.TIME_WINDOW_MIN:
        out.append({"code": "time_window", "fact_ids": ids("minutes_available")})
    if by_key.get("phase", [{}])[0].get("value") == "cut":
        out.append({"code": "cut_priority_retention", "fact_ids": ids("phase")})
    return out


def movements_from_plan(conn: Any, plan: dict[str, Any]) -> list[Movement]:
    """Plan exercises as :class:`Movement` rows; roles come from how many muscles each credits."""
    out: list[Movement] = []
    for i, ex in enumerate(e for b in plan.get("blocks") or [] for e in b.get("exercises") or []):
        name = str(ex.get("name") or "")
        if not name:
            continue
        rows = conn.execute(
            "SELECT muscle, role FROM exercise_muscle WHERE lower(exercise_name) = lower(?)", [name]
        ).fetchall()
        credits = frozenset(r[0] for r in rows)
        prim = next((r[0] for r in rows if r[1] == "primary"), "")
        role = "benchmark" if i == 0 else "compound" if len(credits) > 1 else "isolation"
        out.append(Movement(name, prim, role, int(ex.get("sets") or 0), credits, protected=i == 0))
    return out


def build_record(
    *,
    plan_date: date,
    phase: str,
    session_day: str | None,
    minutes: int,
    minutes_source: str,
    gates: dict[str, Any],
    as_of: str,
    next_day: dict[str, Any] | None = None,
    movements: list[Movement] | None = None,
    benchmark: str | None = None,
    trials: list[str] | None = None,
    owed_regions: list[str] | None = None,
    volume_rules: list[dict[str, Any]] | None = None,
    selection_rules: list[dict[str, Any]] | None = None,
    alternative: dict[str, Any] | None = None,
    unknowns: list[str] | None = None,
    plan_status: str = "eligible",
    state_fp: str = "",
    schedule_fp: str = "",
    revision: int | None = None,
    question_id: str | None = None,
    previous: dict[str, Any] | None = None,
    meso: dict[str, Any] | None = None,
    scheduled: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose the compact decision object; everything in it is data, never model output.

    ``previous`` is the decision of the revision this one supersedes; the deltas and the
    reasons that explain them land in ``changes``.
    """
    if plan_status not in STATUSES:
        raise ValueError(f"unknown status {plan_status!r}")
    opener = movements[0].name if movements else None
    facts = _facts(
        phase=phase,
        minutes=minutes,
        minutes_source=minutes_source,
        gates=gates,
        next_day=next_day,
        benchmark=benchmark,
        opener=opener,
        trials=trials or [],
        owed_regions=owed_regions or [],
        volume_rules=volume_rules or [],
        selection_rules=selection_rules or [],
        as_of=as_of,
        meso=meso,
        session_day=session_day,
        lifts=[m.name for m in movements or []],
        scheduled=scheduled,
    )
    reasons = _reasons(facts, minutes)
    short = None
    protected: list[str] = []
    optional: list[str] = []
    if movements:
        protected = [
            m.name for m in movements if m.protected or m.role in ("benchmark", "compound")
        ]
        optional = [m.name for m in movements if m.role in ("isolation", "core", "optional")]
        trial_lifts = frozenset(f["value"] for f in facts if f["key"] == "active_trial")
        cand = shorten_session(
            movements, SHORT_WINDOW_MIN, benchmark=benchmark, assigned=trial_lifts
        )
        if cand["status"] == "feasible" and cand["validated"] and minutes > SHORT_WINDOW_MIN:
            short = {
                "minutes": SHORT_WINDOW_MIN,
                "keeps": cand["items"],
                "dropped": [d["name"] for d in cand["dropped"]],
                "trimmed": cand["trimmed"],
            }
    applied = registry.applied(
        reasons, _caps(facts), _codes(facts) + (["session_trim_order"] if short else [])
    )
    record = {
        "version": RECORD_VERSION,
        "rule_version": RULE_VERSION,
        "as_of": as_of,
        "plan_date": plan_date.isoformat(),
        "phase": phase,
        "session_day": session_day,
        "minutes_available": minutes,
        "status": plan_status,
        "facts": facts,
        "reasons": reasons,
        "rules": applied,
        "protected": protected,
        "optional": optional,
        "short_variant": short,
        "alternative": alternative,
        "unknowns": [*(unknowns or []), *registry.evidence_unknowns(applied)],
        "lab_refs": registry.lab_refs(applied),
        "question_id": question_id,
        "revision": revision,
        "state_fingerprint": state_fp,
        "schedule_fingerprint": schedule_fp,
    }
    record["changes"] = diff_records(previous, record)
    record["answers"] = answers(record)
    return record


_DIFF_FIELDS = ("session_day", "minutes_available", "status", "phase")


def diff_records(prev: dict[str, Any] | None, new: dict[str, Any]) -> list[dict[str, Any]]:
    """Revision-to-revision deltas, each with the reasons the record itself can support.

    A changed field is attributed to ``schedule_changed`` / ``state_changed`` only when the
    matching fingerprint moved; with neither moved the cause is listed as ``plan_resubmitted``.
    Reason codes gained or lost are separate entries. Nothing is inferred beyond the records.
    """
    if not prev:
        return []
    because = []
    if prev.get("schedule_fingerprint") != new.get("schedule_fingerprint"):
        because.append("schedule_changed")
    if prev.get("state_fingerprint") != new.get("state_fingerprint"):
        because.append("state_changed")
    out: list[dict[str, Any]] = []
    for f in _DIFF_FIELDS:
        if prev.get(f) != new.get(f):
            out.append(
                {
                    "field": f,
                    "from": prev.get(f),
                    "to": new.get(f),
                    "because": because or ["plan_resubmitted"],
                }
            )
    old_codes = {r["code"] for r in prev.get("reasons", [])}
    new_codes = {r["code"] for r in new.get("reasons", [])}
    out += [{"field": "reason_added", "to": c} for c in sorted(new_codes - old_codes)]
    out += [{"field": "reason_removed", "from": c} for c in sorted(old_codes - new_codes)]
    if prev.get("protected") != new.get("protected"):
        out.append(
            {
                "field": "protected",
                "from": prev.get("protected"),
                "to": new.get("protected"),
                "because": because or ["plan_resubmitted"],
            }
        )
    return out


def variant_token(plan_hash: str, variant: dict[str, Any]) -> str:
    """Binds an acceptance to one revision's exact proposal."""
    return fingerprint({"plan_hash": plan_hash, "variant": variant})


def acceptance_conflicts(record: dict[str, Any], fresh: dict[str, Any]) -> list[str]:
    """Why a proposal's record no longer holds against a freshly rebuilt one, in check order.

    Covers only what the two records alone can show: a canceled slot, moved readiness gates
    and moved availability. Plan validation and revision movement need the database and stay
    with the caller. An empty list means the proposal still stands on these checks.

    Args:
        record: The decision the proposal was generated under.
        fresh: The decision rebuilt from live state for the same plan.

    Returns:
        The conflict reasons, the same strings the accept route returns with its 409.
    """
    out: list[str] = []
    if fresh["minutes_available"] == 0:
        out.append("the gym slot was canceled since the proposal")
    if fresh["state_fingerprint"] != record.get("state_fingerprint"):
        out.append("the readiness gates changed since the proposal")
    if fresh["schedule_fingerprint"] != record.get("schedule_fingerprint"):
        out.append("the availability changed since the proposal")
    return out


def adopt_variant(record: dict[str, Any], of_revision: int) -> dict[str, Any]:
    """The decision for the shortened revision, rebuilt from the kept exercises and adopted time.

    The input record is not mutated. ``original_minutes`` keeps the calendar window the
    variant was cut from; ``minutes_available`` and its fact carry the adopted duration.
    Facts that name a dropped exercise are removed and reasons are regenerated from the
    surviving facts, so no code repeats and none cites a missing fact.
    """
    sv = record["short_variant"]
    keeps = set(sv["keeps"])
    gone = set(sv["dropped"])

    def names_dropped(f: dict[str, Any]) -> bool:
        v = f["value"]
        return any(x in gone for x in (v if isinstance(v, list) else [v]) if isinstance(x, str))

    facts = [
        {**f, "value": sv["minutes"], "source": "adopted_variant"}
        if f["key"] == "minutes_available"
        else dict(f)
        for f in record["facts"]
        if not names_dropped(f)
    ]
    reasons = _reasons(facts, sv["minutes"])
    applied = registry.applied(reasons, _caps(facts), [*_codes(facts), "session_trim_order"])
    new = {
        **record,
        "facts": facts,
        "reasons": reasons,
        "rules": applied,
        "lab_refs": registry.lab_refs(applied),
        "unknowns": [
            *(u for u in record.get("unknowns", []) if not u.startswith("evidence_")),
            *registry.evidence_unknowns(applied),
        ],
        "minutes_available": sv["minutes"],
        "minutes_source": "adopted_variant",
        "original_minutes": record["minutes_available"],
        "short_variant": None,
        "variant_of": of_revision,
        "protected": [n for n in record["protected"] if n in keeps],
        "optional": [n for n in record["optional"] if n in keeps],
    }
    changes = []
    for c in diff_records(record, new):
        if c["field"] == "protected":
            c = {**c, "from": [n for n in c["from"] if n in keeps]}
            if c["from"] == c["to"]:
                continue
        changes.append(c)
    new["changes"] = [
        *changes,
        {"field": "variant", "to": f"{sv['minutes']}-minute", "because": ["accepted_by_user"]},
    ]
    new["answers"] = answers(new)
    return new


def apply_variant_to_plan(
    plan: dict[str, Any], variant: dict[str, Any], of_revision: int
) -> dict[str, Any]:
    """The plan with dropped exercises removed and trimmed ones cut; raises on unexpected shape.

    Only whole-number ``sets`` are rewritten. A plan whose sets are not integers is refused
    rather than guessed at, so no workout is ever invented.
    """
    import copy

    out = copy.deepcopy(plan)
    dropped = set(variant["dropped"])
    trims = {t["name"]: int(t["to_sets"]) for t in variant["trimmed"]}
    for block in out.get("blocks") or []:
        kept = []
        for ex in block.get("exercises") or []:
            name = str(ex.get("name") or "")
            if name in dropped:
                continue
            if name in trims:
                if not isinstance(ex.get("sets"), int):
                    raise ValueError(f"{name}: sets is not a whole number, cannot trim")
                ex["sets"] = min(ex["sets"], trims[name])
            kept.append(ex)
        block["exercises"] = kept
    out["blocks"] = [b for b in out.get("blocks") or [] if b.get("exercises")]
    rec = out.get("recommendation")
    if isinstance(rec, dict):
        rec["estimated_duration_min"] = variant["minutes"]
    out["variant"] = {"minutes": variant["minutes"], "of_revision": of_revision}
    return out


def answers(record: dict[str, Any]) -> dict[str, Any]:
    """Why this / why not the other / what changed / what would change, from the record only."""
    codes = [r["code"] for r in record["reasons"]]
    alt = record.get("alternative")
    would = ["gym time or the court calendar changes"]
    if "gate_limit" in codes:
        would.append("the morning recovery check clears the gate")
    if "protect_court_slot" in codes:
        would.append("the court commitment is moved or canceled")
    return {
        "why_this": codes,
        "why_not_other": None
        if not alt
        else {"session_day": alt.get("session_day"), "reason_code": alt.get("reason_code")},
        "what_changed": record.get("changes", []),
        "what_would_change": would,
    }


def _stale(fact: dict[str, Any], as_of: str) -> bool:
    try:
        return (
            date.fromisoformat(as_of) - date.fromisoformat(fact["as_of"])
        ).days > STALE_FACT_DAYS
    except (KeyError, ValueError):
        return True


def _template_text(record: dict[str, Any]) -> str:
    if record["status"] != "eligible" or not record.get("session_day"):
        word = "Rest" if record["status"] == "rest" else "No valid session"
        return f"{word} today. No workout is generated for a day without a legal session."
    facts = {f["key"]: f["value"] for f in record["facts"]}
    ctx = {
        "benchmark": facts.get("benchmark_first", ""),
        "gate": facts.get("max_intensity", ""),
        "minutes": record["minutes_available"],
        "trial": facts.get("active_trial", ""),
        "regions": " and ".join(facts.get("owed_regions", [])),
    }
    parts = [f"{record['session_day']} · {record['minutes_available']} minutes."]
    for r in record["reasons"][:2]:
        parts.append(REASON_TEXT[r["code"]].format(**ctx))
    sv = record.get("short_variant")
    if sv:
        drop = ", ".join(sv["dropped"]) or "the last accessories"
        parts.append(
            f"If you're down to {sv['minutes']} minutes, use the shorter plan and leave out {drop}."
        )
    return " ".join(parts)


def validate_draft(draft: dict[str, Any] | None, record: dict[str, Any]) -> list[str]:
    """Reasons a model draft is rejected; an empty list means its connective copy may be shown."""
    if not isinstance(draft, dict):
        return ["no draft"]
    errors: list[str] = []
    known = {r["code"]: r for r in record["reasons"]}
    fact_ids = {f["id"]: f for f in record["facts"]}
    for rid in draft.get("reason_ids") or []:
        if rid not in known:
            errors.append(f"reason {rid!r} is not in the record")
            continue
        for fid in known[rid]["fact_ids"]:
            if fid not in fact_ids:
                errors.append(f"fact {fid!r} does not exist")
            elif _stale(fact_ids[fid], record["as_of"]):
                errors.append(f"fact {fid!r} is stale")
    for fid in draft.get("fact_ids") or []:
        if fid not in fact_ids:
            errors.append(f"fact {fid!r} does not exist")
    text = str(draft.get("connective") or "")
    if len(text.split()) > CONNECTIVE_MAX_WORDS:
        errors.append("connective copy is too long")
    allowed = set(re.findall(r"\d+", _template_text(record)))
    if set(re.findall(r"\d+", text)) - allowed:
        errors.append("connective copy introduces a number the record does not hold")
    low = f" {text.lower()} "
    errors += [f"banned claim {w.strip()!r}" for w in BANNED if w in low]
    errors += [f"outcome claim {w!r} is not backed by a source" for w in OUTCOME_CLAIMS if w in low]
    court_intensity = any("court" in f["key"] and "intensity" in f["key"] for f in record["facts"])
    if not court_intensity and any(w in low for w in COURT_WORDS):
        errors += [
            f"court intensity {w!r} is not in the record" for w in INTENSITY_WORDS if w in low
        ]
    for iso in re.findall(r"\d{4}-\d{2}-\d{2}", text):
        if iso > record["as_of"]:
            errors.append("copy refers to a date after the record's as-of date")
    return errors


def render(record: dict[str, Any], draft: dict[str, Any] | None = None) -> dict[str, Any]:
    """First-screen copy: the template over the record, plus validated connective text if any."""
    base = _template_text(record)
    errors = validate_draft(draft, record) if draft is not None else []
    use = draft is not None and not errors and bool(draft.get("connective"))
    text = f"{base} {draft['connective'].strip()}" if use and draft else base
    words = text.split()
    if len(words) > FIRST_SCREEN_MAX_WORDS:
        text = " ".join(words[:FIRST_SCREEN_MAX_WORDS])
        errors.append("first screen was cut to the word limit")
    return {
        "text": text,
        "source": "model" if use else "template",
        "rejected": errors if draft is not None else [],
    }


def summary_lines(record: dict[str, Any] | None) -> list[str]:
    """Short, non-sensitive lines for the planner context and the briefing."""
    if not record:
        return []
    lines = [
        f"DECISION ({record['plan_date']}): {record.get('session_day') or 'none'}, "
        f"{record['minutes_available']} min, status {record['status']}."
    ]
    lines += [f"- reason: {r['code']}" for r in record["reasons"][:3]]
    if record.get("unknowns"):
        lines.append(f"- unknown: {', '.join(record['unknowns'])}")
    return lines


def next_day_row(week: dict[str, Any] | None, plan_date: date) -> dict[str, Any] | None:
    """The availability row for the day after ``plan_date``, if the window holds it."""
    if not week:
        return None
    want = (plan_date + timedelta(days=1)).isoformat()
    return next((d for d in week["days"] if d["date"] == want), None)
