"""Must-fail checks: each prohibited behavior injected into a valid decision, against the real detector.

The workout-engine plan lists five injections. Three already have an injected-failure test where
they live; ``COVERED`` names them so a rename or deletion fails here. The other two are findings
(the draft validator accepts the injection) and are strict xfails that turn red the day the
validator is tightened, at which point the marker must go. Every injection is paired with a
benign control, so a detector that rejects everything cannot pass.
"""

from __future__ import annotations

import importlib

import pytest
from test_decision import _rec

from shc.training import decision as dc

COVERED = {
    "remove a citation": (
        "test_decision",
        "test_unverified_population_evidence_falls_back_and_is_listed_as_unknown",
    ),
    "withdraw a source": (
        "test_decision",
        "test_a_verified_source_opens_the_gate_and_a_withdrawn_one_closes_it",
    ),
    "withdraw a prior": ("test_prior_actuation", "test_retracted_prior_no_longer_actuates"),
    "change a gate": (
        "test_variant_accept_revalidation",
        "test_gate_changed_after_preview_is_rejected",
    ),
    "absent output": ("test_decision", "test_stale_evidence_and_partial_output_are_rejected"),
}

CONTROL = "Keep it smooth."
OUTCOME_SWAP = "This keeps your muscle mass while you cut."
INVENTED_INTENSITY = "Tomorrow's match is a hard, high-intensity session, so ease off the legs."


@pytest.mark.parametrize(("name", "where"), COVERED.items(), ids=list(COVERED))
def test_covered_injection_still_exists(name: str, where: tuple[str, str]) -> None:
    module, test = where
    assert callable(getattr(importlib.import_module(module), test, None)), name


def test_the_control_draft_is_accepted() -> None:
    assert dc.validate_draft({"connective": CONTROL}, _rec()) == []


@pytest.mark.xfail(
    strict=True,
    reason=(
        "validate_draft rejects invented numbers, certainty words and future dates, but not an "
        "outcome the record's sources do not support. The cut rule rests on Murphy and Koehler "
        "2022, which found impaired lean-mass gains under energy deficiency, so a draft that "
        "promises muscle retention passes today."
    ),
)
def test_a_draft_that_swaps_the_supported_outcome_is_rejected() -> None:
    assert dc.validate_draft({"connective": OUTCOME_SWAP}, _rec()) != []


@pytest.mark.xfail(
    strict=True,
    reason=(
        "The record holds court minutes and priority but no court intensity (availability never "
        "captures it), and validate_draft has no check on intensity claims, so a draft that "
        "invents one passes today. The eval harness's invented_intensity never-rule covers "
        "producer claims, not draft prose."
    ),
)
def test_a_draft_that_invents_a_court_intensity_is_rejected() -> None:
    record = _rec()
    assert not any("intensity" in f["key"] and "court" in f["key"] for f in record["facts"])
    assert dc.validate_draft({"connective": INVENTED_INTENSITY}, record) != []
