"""STRIDE milestone 5, acceptance 26: audience drafts filter inputs first."""

from __future__ import annotations

import json
import logging

import pytest

from shc.stride.derive import derive_today
from shc.stride.drafts import AUDIENCES, build_draft
from shc.stride.fixture import demo_now, demo_records
from shc.stride.models import LocalOverrides, LocalView

PHRASE = "ZEBRA-PRIVATE-7731"


def _ctx():
    records = demo_records()
    local = LocalOverrides(view=LocalView(resume_note=f"resume {PHRASE}"))
    return records, derive_today(records, local, demo_now())


def test_stride_26_no_private_phrase_in_inputs_drafts_or_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    records, state = _ctx()
    caplog.set_level(logging.DEBUG)
    for audience in AUDIENCES:
        d = build_draft(records, state, audience, [f"note {PHRASE}"], person="Jo")
        assert PHRASE not in json.dumps(d.model_dump(mode="json"))
        assert d.local_only and not d.closes_item
    assert PHRASE not in caplog.text


def test_stride_26_audience_switch_rebuilds_from_allowed_facts() -> None:
    records, state = _ctx()
    standup = build_draft(records, state, "standup", None)
    leadership = build_draft(records, state, "leadership", None)
    assert standup.text != leadership.text
    assert {f.kind for f in standup.inputs} <= {"decision", "blocker", "pr"}
    assert {f.kind for f in leadership.inputs} <= {"outcome", "risk", "decision"}
    assert build_draft(records, state, "standup", None) == standup


def test_stride_26_one_on_one_needs_the_person_and_keeps_only_their_promises() -> None:
    records, state = _ctx()
    assert build_draft(records, state, "one_on_one", None).inputs == []
    jo = build_draft(records, state, "one_on_one", None, person="Jo")
    assert [f.person for f in jo.inputs] == ["Jo"]
    pp = build_draft(records, state, "product_partner", None)
    assert all(f.person is None for f in pp.inputs)


def test_stride_26_unknown_audience_rejected() -> None:
    records, state = _ctx()
    with pytest.raises(ValueError):
        build_draft(records, state, "everyone", None)
