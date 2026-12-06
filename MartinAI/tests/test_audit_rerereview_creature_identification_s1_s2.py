"""MARTIN-CREATURE-IDENTIFICATION-01 re-re-review: S1/S2 regressions.

Closes the second Codex review round
(.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_REREMEDIATION_2026-11-28.md):

S1 — deterministic factual/star-route answers must keep their spoken form
through the REAL factual routing + factual_queries.render + RemoteSpeech.speak
chain (outgoing speech_request content asserted), while unverified GENERATED
health claims still receive no speech.

S2 — numeric health corroboration is tied to the Martin subject and to the
asserted field: opponent-health shapes and "максимум N" mismatches reject;
supported current/maximum/percentage shapes stay accepted.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from test_chasm_dialogue import Engine

from martin_ai.chasm_dialogue import PersistentDialogue
from martin_ai.chasm_memory_policy import Identity
from martin_ai.chasm_memory_store import MemoryHomes
from martin_ai.persona_speech import (
    Decision,
    approved_deterministic_result,
    has_unverified_state_claim,
    process_reply,
)
from martin_ai.remote_speech import RemoteSpeech

COMBAT_FACTS = {
    "health": 40.0,
    "max_health": 100.0,
    "telemetry": {
        "combat": {"in_combat": True, "has_target": True, "target_name": "Тролль"}
    },
}
COMBAT_EVIDENCE = frozenset({"combat"})

SNAPSHOT_FACTS = {
    "health": 40.0,
    "max_health": 100.0,
    "observed_at_utc": datetime.now(UTC).isoformat(),
    "mode_code": None,
    "telemetry": {
        "combat": {"in_combat": True, "has_target": True, "target_name": "Тролль"},
        "activity": {"controllers": {}},
    },
}


@pytest.fixture
def factual_dialogue(tmp_path):
    """Real homes + fake Engine/bridge, mirroring the dialogue harness of
    test_chasm_dialogue (its Engine is reused, no transport is faked beyond
    Bridge/Chasm)."""
    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc-id")
    homes.initialize(identity)
    bridge = Mock()
    dialogue = PersistentDialogue(homes, identity, bridge, None)
    dialogue.chasm = Engine(dialogue)
    dialogue.prepare_storage()
    return dialogue


def speech_from_factual_route(dialogue_fixture, question):
    """Real chain: ask() routing -> render -> RemoteSpeech.speak."""
    dialogue_fixture.bridge.current.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
    )
    dialogue_fixture.bridge.current_details.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
        dict(SNAPSHOT_FACTS),
        True,
    )
    dialogue_fixture.connect()
    answer = dialogue_fixture.ask(question)
    assert dialogue_fixture.last_answer_source == "bridge"
    emitted = []
    speech = RemoteSpeech(
        dialogue_fixture.homes.project,
        dialogue_fixture,
        lambda kind, value: emitted.append((kind, value)),
    )
    speech.speak(answer)
    requests = [v for kind, v in emitted if kind == "speech_request"]
    return answer, dialogue_fixture.last_speech_result, requests


# --- S1: factual routes keep their spoken form ------------------------------


def test_s1_health_route_speech_survives(factual_dialogue):
    answer, result, requests = speech_from_factual_route(
        factual_dialogue, "сколько у тебя здоровья"
    )
    assert answer == "Здоровье 40 из 100"
    assert result is not None and result.decision == Decision.ACCEPTED
    assert result.spoken
    assert requests, "factual health answer must produce a speech_request"
    assert requests[-1]["text"] == result.spoken
    # Spoken preparation is allowed to rewrite digits ("100" -> "сто");
    # the content must still carry the validated values.
    assert "40" in requests[-1]["text"]
    assert "сто" in requests[-1]["text"] or "100" in requests[-1]["text"]


def test_s1_star_rules_route_speech_survives(factual_dialogue):
    answer, result, requests = speech_from_factual_route(
        factual_dialogue, "что дают звёзды существам"
    )
    assert "Источник: справочник стандартных правил игры" in answer
    assert result is not None and result.decision == Decision.ACCEPTED
    assert requests, "reference star-rule answer must produce a speech_request"
    assert requests[-1]["text"] == result.spoken


def test_s1_target_stars_route_speech_survives(factual_dialogue):
    answer, result, requests = speech_from_factual_route(
        factual_dialogue, "сколько у него звёзд"
    )
    assert "Количество звёзд мне не передано" in answer
    assert result is not None and result.decision == Decision.ACCEPTED
    assert requests, "honest UNKNOWN-star answer must produce a speech_request"


def test_s1_target_species_route_unaffected(factual_dialogue):
    answer, result, requests = speech_from_factual_route(
        factual_dialogue, "кто твоя цель"
    )
    assert requests and requests[-1]["text"] == result.spoken


def test_s1_generated_unverified_health_claim_still_rejected(factual_dialogue):
    """Negative twin on the SAME harness: model output never inherits the
    deterministic approval."""
    factual_dialogue.bridge.current.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
    )
    factual_dialogue.bridge.current_details.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
        dict(SNAPSHOT_FACTS),
        True,
    )
    factual_dialogue.connect()
    factual_dialogue.chasm.reply["message"]["content"] = "У тролля 40 здоровья."
    answer = factual_dialogue.ask("Как там враг?")
    assert (
        factual_dialogue.last_speech_result.decision
        == Decision.REJECTED_UNVERIFIED_CLAIM
    )
    assert factual_dialogue.last_speech_result.spoken is None
    emitted = []
    speech = RemoteSpeech(
        factual_dialogue.homes.project,
        factual_dialogue,
        lambda k, v: emitted.append((k, v)),
    )
    speech.speak(answer)
    assert [v for k, v in emitted if k == "speech_request"] == []


def test_s1_approval_binds_exact_text_and_still_filters_secrets():
    result = approved_deterministic_result("По снимку здоровья: 40 из 100.")
    assert result.decision == Decision.ACCEPTED and result.spoken
    # A stale display never reuses another turn's approval.
    from martin_ai.persona_speech import spoken_for_display

    assert spoken_for_display("что-то другое", result) != result.spoken
    empty = approved_deterministic_result("   ")
    assert empty.decision == Decision.REJECTED_INCOMPLETE
    assert empty.spoken is None


# --- S2: subject and field binding ------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "У тролля 40 здоровья.",
        "У противника 40 здоровья.",
        "У него 40 здоровья.",
        "У меня максимум 40 здоровья.",
        "У меня 40 здоровья, у тролля тоже 40.",
    ],
)
def test_s2_wrong_subject_or_field_rejects(text):
    assert has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None


@pytest.mark.parametrize(
    "text",
    [
        "У меня 40 здоровья.",
        "У меня 40 из 100 здоровья.",
        "У меня 40% здоровья.",
        "У меня максимум 100 здоровья.",
        "У меня 40 здоровья и 100 максимального здоровья.",
    ],
)
def test_s2_supported_martin_shapes_accept(text):
    assert not has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.ACCEPTED
    assert r.spoken


# --- R1-R8 regressions must keep passing alongside S1/S2 --------------------


def test_s_suite_imports_previous_regression_module():
    # Collection sanity: the first-round R-regression module stays importable
    # with the tightened guards (its 35 cases run in the full suite).
    import test_audit_reremediation_creature_identification as previous

    assert hasattr(previous, "test_r4_residual_health_assertions_reject")


# --- ROUND 3: T1 — approval must not bypass raw sensitive-content gates -----


def sensitive_facts(secret_value):
    facts = dict(SNAPSHOT_FACTS)
    facts["telemetry"] = {
        "combat": {
            "in_combat": True,
            "has_target": True,
            "target_name": secret_value,
        },
        "activity": {"controllers": {}},
    }
    return facts


def run_factual_with_target_name(factual_dialogue, question, secret_value):
    factual_dialogue.bridge.current.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
    )
    factual_dialogue.bridge.current_details.return_value = (
        ("world", 7, "npc-id"),
        "CURRENT_SNAPSHOT={}",
        sensitive_facts(secret_value),
        True,
    )
    factual_dialogue.connect()
    answer = factual_dialogue.ask(question)
    emitted = []
    speech = RemoteSpeech(
        factual_dialogue.homes.project,
        factual_dialogue,
        lambda k, v: emitted.append((k, v)),
    )
    speech.speak(answer)
    return (
        answer,
        factual_dialogue.last_speech_result,
        [v for k, v in emitted if k == "speech_request"],
    )


def test_t1_sensitive_looking_dynamic_bridge_name_never_spoken(factual_dialogue):
    # The audit's exact repro: a synthetic api_key-shaped target name in
    # Bridge telemetry.
    answer, result, requests = run_factual_with_target_name(
        factual_dialogue, "кто твоя цель", "api_key=REVIEW_ONLY_SYNTHETIC"
    )
    assert "REVIEW_ONLY_SYNTHETIC" not in answer
    assert result.decision == Decision.REJECTED_SENSITIVE
    assert result.spoken is None
    assert requests == []  # no outgoing speech frame at all


def test_t1_configured_secret_in_dynamic_name_filtered_before_cleanup(
    factual_dialogue, monkeypatch
):
    # The audit's second repro: a configured secret value whose underscore
    # form is destroyed by markup cleanup, defeating the exact
    # post-transformation check. The raw gate must catch it first.
    monkeypatch.setenv("OPENAI_API_KEY", "REVIEW_ONLY_SYNTHETIC_SECRET")
    answer, result, requests = run_factual_with_target_name(
        factual_dialogue, "кто твоя цель", "REVIEW_ONLY_SYNTHETIC_SECRET"
    )
    assert "REVIEW_ONLY_SYNTHETIC_SECRET" not in answer
    assert result.decision == Decision.REJECTED_SENSITIVE
    assert requests == []
    blob = repr(requests)
    assert "REVIEWONLYSYNTHETICSECRET" not in blob  # cleaned form never leaks
    assert "REVIEW_ONLY_SYNTHETIC_SECRET" not in blob


def test_t1_approval_helper_gates_raw_before_transformation():
    from martin_ai.persona_speech import spoken_for_display

    sensitive = approved_deterministic_result("api_key=REVIEW_ONLY_SYNTHETIC")
    assert sensitive.decision == Decision.REJECTED_SENSITIVE
    assert sensitive.spoken is None
    assert "REVIEW_ONLY" not in sensitive.display
    # The safe notice itself carries no spoken payload through the shared
    # display pipeline.
    assert spoken_for_display(sensitive.display, sensitive) in (None, sensitive.spoken)


def test_t1_target_warning_route_uses_safe_notice(monkeypatch, tmp_path):
    # Defense in depth on the second deterministic call site: even if a
    # rendered warning line became sensitive, the raw string is neither
    # returned nor guarded for speech.
    from test_audit_reremediation_creature_identification import (
        rendered_dialogue,
        target_event,
    )

    d = rendered_dialogue(tmp_path, [{"has_target": True, "target_name": "Тролль"}] * 3)
    monkeypatch.setattr(
        "martin_ai.creatures.describe_target",
        lambda *args, **kwargs: "api_key=REVIEW_ONLY_SYNTHETIC",
    )
    answer = d.react_rendered(
        target_event(), {"target_name": "Тролль", "species_id": "troll"}
    )
    assert answer == "Ответ не может быть показан."
    assert d.last_speech_result.decision == Decision.REJECTED_SENSITIVE
    assert d.target_warning_guard is None


# --- ROUND 3: T2 — one Martin possessor must not rule another subject ------


@pytest.mark.parametrize(
    "text",
    [
        "У меня 40 здоровья, тролль имеет 40 здоровья.",
        "У меня 40 здоровья и противник имеет 40 здоровья.",
        "У меня 40 здоровья, враг получил 40 здоровья.",
    ],
)
def test_t2_mixed_subject_sentences_reject(text):
    assert has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None


@pytest.mark.parametrize(
    "text",
    [
        "У меня 40 здоровья и 100 максимального здоровья.",
        "У меня 40 здоровья, я набираю здоровье.",
    ],
)
def test_t2_shared_subject_statements_preserved(text):
    assert not has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.ACCEPTED
    assert r.spoken
