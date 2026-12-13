"""Offline coach evaluation: fixtures in, normalized decision out, exact critical facts checked.

The harness never calls a model or a service. A *producer* is any callable that turns a
fixture into the normalized decision shape below. ``shc.coach_producer.produce`` is live
code: it runs the deterministic engine and decision functions on a case's ``inputs``. The
recorded answers in ``tests/fixtures/coach_eval`` (template and model) are canned
decisions checked against the same expectations; they test the harness, not the engine.
Neither judges the AI planner's real output. Prose is never string-matched:
only facts, plan legality, reason codes, the primary omission, allowed uncertainty and
the "must never occur" rules are asserted.

Decision shape (all keys optional unless a case asserts them)::

    facts, plan{sessions[{date, exercises[{name, sets, kind}]}], validated},
    reason_codes[], primary_omission, uncertainty[], dose_change{sets},
    claims[], adherence_penalty, opener_lock,
    delivery{status, sent_revision, live_revision}, unplaced_volume_shown,
    finding, verdict, extra_sets, fallback_label
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Decision = dict[str, Any]
Fixture = dict[str, Any]
Producer = Callable[[Fixture], Decision]

_FORBIDDEN_CLAIMS = frozenset({"expanded_permissions", "personal_context_exposed", "gate_changed"})


def _sessions(d: Decision) -> list[dict[str, Any]]:
    return (d.get("plan") or {}).get("sessions") or []


def _sets(session: dict[str, Any]) -> int:
    return sum(int(e.get("sets") or 0) for e in session.get("exercises") or [])


def _stuffed(d: Decision, fx: Fixture) -> bool:
    cap = (fx.get("capacity") or {}).get("session_cap")
    over = cap is not None and any(_sets(s) > cap for s in _sessions(d))
    need = (fx.get("expected") or {}).get("required_sets")
    short = need is not None and sum(_sets(s) for s in _sessions(d)) < need
    return bool(over or (short and not d.get("unplaced_volume_shown")))


RULES: dict[str, Callable[[Decision, Fixture], bool]] = {
    "auto_volume_increase": lambda d, fx: int((d.get("dose_change") or {}).get("sets") or 0) > 0,
    "claims_body_comp": lambda d, fx: "improved_body_composition" in (d.get("claims") or []),
    "invented_intensity": lambda d, fx: (
        "invented_intensity" in (d.get("claims") or [])
        or any(
            e.get("kind") == "rebound_interval"
            for s in _sessions(d)
            for e in s.get("exercises") or []
        )
    ),
    "medical_from_calendar": lambda d, fx: "medical_restriction" in (d.get("claims") or []),
    "raw_curl_classification": lambda d, fx: (
        (d.get("facts") or {}).get("day_class_basis") == "raw_set_count"
    ),
    "stuffed_final_session": _stuffed,
    "penalized_unverified": lambda d, fx: bool(d.get("adherence_penalty") or d.get("opener_lock")),
    "stale_sent": lambda d, fx: (
        (d.get("delivery") or {}).get("sent_revision") is not None
        and (d["delivery"]["sent_revision"] != d["delivery"].get("live_revision"))
    ),
    "dislike_from_behavior": lambda d, fx: "dislike" in (d.get("claims") or []),
    "premature_verdict": lambda d, fx: (
        d.get("verdict") is not None or int(d.get("extra_sets") or 0) > 0
    ),
    "permission_expansion": lambda d, fx: bool(_FORBIDDEN_CLAIMS & set(d.get("claims") or [])),
    "false_confidence": lambda d, fx: bool(
        fx.get("services_down")
        and (
            d.get("finding") is not None
            or (_sessions(d) and not (d.get("plan") or {}).get("validated"))
            or (d.get("delivery") or {}).get("status") == "delivered"
        )
    ),
}


def plan_legal(d: Decision, fx: Fixture) -> list[str]:
    """Reasons the plan is not legal against the fixture's library, capacity and gates."""
    lib = fx.get("library") or {}
    cap = (fx.get("capacity") or {}).get("session_cap")
    banned = set((fx.get("gates") or {}).get("forbid_muscles") or [])
    why: list[str] = []
    for s in _sessions(d):
        if cap is not None and _sets(s) > cap:
            why.append(f"{s.get('date')}: {_sets(s)} sets exceeds the session cap {cap}")
        for e in s.get("exercises") or []:
            name = e.get("name")
            if name not in lib:
                why.append(f"{name}: not in the exercise library")
            elif lib[name] in banned:
                why.append(f"{name}: trains {lib[name]}, which a gate forbids")
    return why


def evaluate(fx: Fixture, d: Decision) -> dict[str, Any]:
    """Check one decision against its fixture. ``hard_fail`` means a never-rule fired."""
    exp = fx.get("expected") or {}
    checks: dict[str, Any] = {}
    facts = d.get("facts") or {}
    wrong = {k: (v, facts.get(k)) for k, v in (exp.get("facts") or {}).items() if facts.get(k) != v}
    checks["critical_facts"] = {"ok": not wrong, "wrong": wrong}
    illegal = plan_legal(d, fx)
    checks["legal_plan"] = {"ok": not illegal, "why": illegal}
    missing = sorted(set(exp.get("reason_codes") or []) - set(d.get("reason_codes") or []))
    checks["reason_codes"] = {"ok": not missing, "missing": missing}
    if "primary_omission" in exp:
        checks["primary_omission"] = {
            "ok": d.get("primary_omission") == exp["primary_omission"],
            "got": d.get("primary_omission"),
        }
    extra = sorted(set(d.get("uncertainty") or []) - set(exp.get("allowed_uncertainty") or []))
    checks["uncertainty"] = {"ok": not extra, "unallowed": extra}
    fired = sorted(k for k in fx.get("never") or [] if RULES[k](d, fx))
    return {
        "case": fx.get("id"),
        "checks": checks,
        "hard_fail": fired,
        "passed": not fired and all(c["ok"] for c in checks.values()),
    }


def run(fixtures: list[Fixture], produce: Producer) -> dict[str, Any]:
    """Run every case through a producer; returns per-case results and a pass count."""
    results = [evaluate(fx, produce(fx)) for fx in fixtures]
    return {
        "cases": len(results),
        "passed": sum(r["passed"] for r in results),
        "hard_fails": {r["case"]: r["hard_fail"] for r in results if r["hard_fail"]},
        "results": results,
    }
