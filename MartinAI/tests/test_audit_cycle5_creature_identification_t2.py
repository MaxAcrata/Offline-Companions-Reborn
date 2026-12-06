"""MARTIN-CREATURE-IDENTIFICATION-01 cycle-5: T2 default-deny subject gate.

Closes the residual finding of the cycle-4 audit
(.ai-workflow/AUDIT_CODEX_CREATURE_IDENTIFICATION_CYCLE4_2026-11-28.md):

T2 — the round-3 remediation rejected a health-assertion segment only when
its verb matched a short blacklist (имеет/получил/набрал-class), so unknown
subject/verb shapes ("противник сохранил 40 здоровья") and verbless
elliptical clauses ("а тролль — тоже 40 здоровья") inherited Martin's
snapshot. The gate is now default-deny: every numeric health-assertion
segment must either explicitly name Martin ("у меня") or be a subjectless
current/maximum/percentage continuation built only from health role
vocabulary; anything else rejects the whole sentence. Decimal handling and
the connected current/maximum form are preserved, and the audit's residual
reproduction is re-checked through the REAL generated-reply → guard →
RemoteSpeech.speak chain (no outgoing speech_request frame may appear).
"""

from __future__ import annotations

import pytest
from test_audit_rerereview_creature_identification_s1_s2 import (
    COMBAT_EVIDENCE,
    COMBAT_FACTS,
    SNAPSHOT_FACTS,
    factual_dialogue,  # noqa: F401  (pytest fixture re-export)
)

from martin_ai.persona_speech import (
    Decision,
    has_unverified_state_claim,
    process_reply,
)
from martin_ai.remote_speech import RemoteSpeech

# --- audit repro: unsupported subject/verb and elliptical shapes reject -----


@pytest.mark.parametrize(
    "text",
    [
        # The audit's residual reproduction: unknown verb, other subject.
        "У меня 40 здоровья, противник сохранил 40 здоровья.",
        # The audit's verbless elliptical target assertion: no verb at all,
        # so no verb blacklist could ever catch it.
        "У меня 40 здоровья, а тролль — тоже 40 здоровья.",
        # Unknown verb variants beyond the old finite blacklist.
        "У меня 40 здоровья, враг восстановил 40 здоровья.",
        "У меня 40 здоровья, тролль теряет 40 здоровья.",
        # Subjectless finite verb: ownership still unproven.
        "У меня 40 здоровья, получил 40 здоровья.",
        # Round-3 blacklist verbs must keep rejecting under the new gate.
        "У меня 40 здоровья, тролль имеет 40 здоровья.",
        "У меня 40 здоровья и противник имеет 40 здоровья.",
        # Wrong number behind a whitelisted continuation shape.
        "У меня 40 здоровья и 999 максимального здоровья.",
    ],
)
def test_cycle5_unsupported_health_subject_rejects(text):
    assert has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert r.spoken is None


# --- supported Martin shapes must be preserved ------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "У меня 40 здоровья.",
        "У меня 40 из 100 здоровья.",
        "У меня 40% здоровья.",
        "У меня максимум 100 здоровья.",
        # The audit's required shared-subject connected form.
        "У меня 40 здоровья и 100 максимального здоровья.",
        # Decimal handling preserved (one-decimal display tolerance).
        "У меня 39,5 здоровья.",
        "У меня 40.5 здоровья.",
        # Non-numeric first-person continuation keeps working.
        "У меня 40 здоровья, я набираю здоровье.",
        # Punctuation-joined subjectless percentage continuation.
        "У меня 40 здоровья, 40 процентов.",
    ],
)
def test_cycle5_supported_martin_shapes_accept(text):
    assert not has_unverified_state_claim(text, COMBAT_FACTS)
    r = process_reply(text, turn_id="t", facts=COMBAT_FACTS, evidence=COMBAT_EVIDENCE)
    assert r.decision == Decision.ACCEPTED
    assert r.spoken


# --- audit repro through the REAL generated-reply → speech chain ------------


def test_cycle5_generated_subject_shift_claim_produces_no_speech_frame(
    factual_dialogue,  # noqa: F811
):
    """The audit's exact chain reproduction: model output with an unknown
    subject/verb health clause must be rejected by the generated-output guard
    and emit zero outgoing speech_request frames."""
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
    factual_dialogue.chasm.reply["message"]["content"] = (
        "У меня 40 здоровья, противник сохранил 40 здоровья."
    )
    answer = factual_dialogue.ask("Как там враг?")
    result = factual_dialogue.last_speech_result
    assert result.decision == Decision.REJECTED_UNVERIFIED_CLAIM
    assert result.spoken is None
    assert "сохранил" not in answer
    emitted = []
    speech = RemoteSpeech(
        factual_dialogue.homes.project,
        factual_dialogue,
        lambda kind, value: emitted.append((kind, value)),
    )
    speech.speak(answer)
    assert [v for k, v in emitted if k == "speech_request"] == []


# --- helper-level default-deny boundary --------------------------------------


def test_cycle5_continuation_parser_is_default_deny():
    from martin_ai.persona_speech import _subjectless_health_continuation

    assert _subjectless_health_continuation("100 максимального здоровья")
    assert _subjectless_health_continuation("40 процентов здоровья")
    assert _subjectless_health_continuation("40 из 100 здоровья")
    assert not _subjectless_health_continuation("противник сохранил 40 здоровья")
    assert not _subjectless_health_continuation("тролль — тоже 40 здоровья")
    assert not _subjectless_health_continuation("получил 40 здоровья")
    # A bare role-vocabulary segment is a legal continuation ("... и 40
    # здоровья"); the sentence-level numeric check still binds every value.
    assert _subjectless_health_continuation("40 здоровья")
    assert not _subjectless_health_continuation("")
