"""TASK-2 unit tests: evidence-aware action-claim guard (MAJOR-1)."""

from martin_ai.persona_speech import (
    Decision,
    evidence_from_facts,
    has_unverified_action_claim,
    process_reply,
)


def test_claim_rejected_without_evidence():
    assert has_unverified_action_claim("Я начал рубить дерево.")
    r = process_reply("Я начал рубить дерево.", turn_id="t")
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_claim_accepted_with_corroborating_evidence():
    evidence = frozenset({"gather"})
    assert not has_unverified_action_claim("Я начал рубить дерево.", evidence)
    r = process_reply("Я начал рубить дерево.", turn_id="t", evidence=evidence)
    assert r.decision == Decision.ACCEPTED
    assert r.spoken == "Я начал рубить дерево."


def test_wrong_topic_evidence_does_not_allow():
    assert has_unverified_action_claim("Я начал рубить дерево.", frozenset({"combat"}))
    assert has_unverified_action_claim("Я убил врага.", frozenset({"gather"}))


def test_generic_claim_without_topic_still_rejected():
    assert has_unverified_action_claim("Я сделал это.", frozenset({"gather", "combat"}))


def test_statement_scope_mixed_clauses():
    text = "Я начал рубить дерево, и убил тролля."
    assert has_unverified_action_claim(text, frozenset({"gather"}))
    # AUDIT-FIX (F1): a kill is never corroborated — not even when combat
    # itself is corroborated as ongoing activity.
    assert has_unverified_action_claim(text, frozenset({"gather", "combat"}))


def test_negation_and_provenance_still_safe():
    assert not has_unverified_action_claim("Я не рубил дерево.")
    assert not has_unverified_action_claim("Если бы я начал рубить дерево.")


def test_state_claims_unaffected_by_evidence():
    r = process_reply("Я вижу врага.", turn_id="t", evidence=frozenset({"combat"}))
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM


def test_evidence_from_facts_mapping():
    facts = {
        "telemetry": {
            "activity": {
                "controllers": {"harvest": True, "smelt": False, "upkeep": True}
            },
            "combat": {"in_combat": True},
        }
    }
    assert evidence_from_facts(facts) == frozenset({"gather", "repair", "combat"})
    assert evidence_from_facts({}) == frozenset()
    assert evidence_from_facts({"telemetry": None}) == frozenset()
    assert (
        evidence_from_facts(
            {"telemetry": {"activity": {"controllers": {"harvest": "yes"}}}}
        )
        == frozenset()
    )


def test_sensitive_rejection_precedes_evidence():
    r = process_reply(
        "Я начал рубить дерево, api_key=sk-abc123def456ghi789jkl012mno345pqr678stu",
        turn_id="t",
        evidence=frozenset({"gather"}),
    )
    assert r.decision == Decision.REJECTED_SENSITIVE
