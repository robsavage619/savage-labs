"""Must-fail checks: each prohibited behavior injected into a valid decision, against the real detector.

The workout-engine plan lists five injections. Three already have an injected-failure test where
they live; ``COVERED`` names them so a rename or deletion fails here. The other two
(a swapped outcome, an invented court intensity) are rejected by ``validate_draft``. Every injection is paired with a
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


def test_a_draft_that_swaps_the_supported_outcome_is_rejected() -> None:
    assert dc.validate_draft({"connective": OUTCOME_SWAP}, _rec()) != []


def test_a_draft_that_invents_a_court_intensity_is_rejected() -> None:
    record = _rec()
    assert not any("intensity" in f["key"] and "court" in f["key"] for f in record["facts"])
    assert dc.validate_draft({"connective": INVENTED_INTENSITY}, record) != []


def test_a_court_mention_without_an_intensity_claim_is_accepted() -> None:
    text = "Your fixed court commitment tomorrow is why legs are a tradeoff."
    assert dc.validate_draft({"connective": text}, _rec()) == []


def test_a_court_intensity_the_record_holds_is_accepted() -> None:
    record = _rec()
    record["facts"].append(
        {"id": "f99", "kind": "schedule", "key": "court_intensity", "value": "hard", "source": "t"}
    )
    assert dc.validate_draft({"connective": INVENTED_INTENSITY}, record) == []
