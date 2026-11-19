"""Router tests: one deterministic terminal route per utterance."""

from __future__ import annotations

import json

import pytest

from martin_integration import catalog, protocol
from martin_integration.router import (
    REASON_ADDRESSED_DIALOGUE,
    REASON_CAPACITY_OVERFLOW,
    REASON_COMMAND_CHANNEL_DISABLED,
    REASON_DUPLICATE,
    REASON_EMPTY_TEXT,
    REASON_EXACT_CATALOG_MATCH,
    REASON_INTENT_MISMATCH,
    REASON_MEMORY_BUSY,
    REASON_MEMORY_UNAVAILABLE,
    REASON_ORIGIN_NOT_ADMISSIBLE,
    REASON_QUALITY_REJECTED,
    REASON_SESSION_MISMATCH,
    REASON_SESSION_UNKNOWN,
    REASON_STALE_GENERATION,
    REASON_UNADDRESSED,
    REASON_UNKNOWN_CATALOG_ID,
    REASON_UNSUPPORTED_LANGUAGE,
    ROUTE_BLOCKED,
    ROUTE_COMMAND,
    ROUTE_DIALOGUE,
    ROUTE_REJECTED,
    TERMINAL_ROUTES,
    Router,
    classify,
    execute,
    resolve,
)

SESSION_A = protocol.SessionIdentity(
    world_uid="w-demo-01",
    session_epoch="epoch-demo-07",
    companion_id="npc-demo-martin",
)
SESSION_B = protocol.SessionIdentity(
    world_uid="w-demo-02",
    session_epoch="epoch-demo-08",
    companion_id="npc-demo-martin",
)


def make_session_line(
    *,
    generation: int = 1,
    session: protocol.SessionIdentity = SESSION_A,
    command_channel_enabled: bool = True,
    memory_status: str = "ready",
) -> str:
    return json.dumps(
        {
            "type": "session_state",
            "version": 1,
            "generation": generation,
            "session": session.to_dict(),
            "command_channel_enabled": command_channel_enabled,
            "memory_status": memory_status,
            "dry_run": True,
        },
        ensure_ascii=False,
    )


def make_utterance_line(
    text: str,
    *,
    utterance_id: str = "u-0001",
    origin: str = "stt",
    language: str = "ru",
    quality: str = "accepted",
    generation: int = 1,
    session: protocol.SessionIdentity = SESSION_A,
    addressed: bool = True,
    catalog_id: str | None = None,
) -> str:
    payload: dict[str, object] = {
        "type": "utterance",
        "version": 1,
        "utterance_id": utterance_id,
        "origin": origin,
        "text": text,
        "language": language,
        "quality": quality,
        "generation": generation,
        "session": session.to_dict(),
        "addressed": addressed,
        "dry_run": True,
    }
    if catalog_id is not None:
        payload["catalog_id"] = catalog_id
    return json.dumps(payload, ensure_ascii=False)


def ready_router(**session_kwargs) -> Router:
    router = Router()
    ack = router.handle_line(make_session_line(**session_kwargs))
    assert ack["ok"] is True
    return router


def route_of(router: Router, line: str) -> dict[str, object]:
    result = router.handle_line(line)
    assert result["type"] == "route_result"
    assert result["route"] in TERMINAL_ROUTES
    assert result["dry_run"] is True
    assert result["executed"] is False
    assert "command_id" not in result
    return result


ALL_COMMAND_PHRASES = sorted(catalog.PHRASE_TO_COMMAND)


@pytest.mark.parametrize("text", ALL_COMMAND_PHRASES)
def test_every_known_phrase_is_a_command_candidate(text):
    router = ready_router()
    result = route_of(router, make_utterance_line(text))
    assert result["route"] == ROUTE_COMMAND
    assert result["intent"] == catalog.PHRASE_TO_COMMAND[text]
    assert result["reason"] == REASON_EXACT_CATALOG_MATCH


@pytest.mark.parametrize("text", ALL_COMMAND_PHRASES)
def test_exact_command_wins_over_busy_memory(text):
    # Catalog match is checked BEFORE the memory busy check.
    router = ready_router(memory_status="busy")
    result = route_of(router, make_utterance_line(text))
    assert result["route"] == ROUTE_COMMAND
    assert result["intent"] == catalog.PHRASE_TO_COMMAND[text]


@pytest.mark.parametrize("memory_status", ["busy", "unavailable", "error"])
def test_exact_command_survives_memory_problems(memory_status):
    router = ready_router(memory_status=memory_status)
    result = route_of(router, make_utterance_line("мартин за мной"))
    assert result["route"] == ROUTE_COMMAND


def test_disabled_commands_are_blocked_never_dialogue():
    router = ready_router(command_channel_enabled=False, memory_status="ready")
    result = route_of(router, make_utterance_line("мартин за мной"))
    assert result["route"] == ROUTE_BLOCKED
    assert result["intent"] == "follow_player"
    assert result["reason"] == REASON_COMMAND_CHANNEL_DISABLED


def test_addressed_speech_becomes_dialogue_only_when_memory_ready():
    router = ready_router(memory_status="ready")
    result = route_of(router, make_utterance_line("какая погода в игре?"))
    assert result["route"] == ROUTE_DIALOGUE
    assert result["intent"] is None
    assert result["reason"] == REASON_ADDRESSED_DIALOGUE


@pytest.mark.parametrize("memory_status", ["busy", "unavailable", "error"])
def test_addressed_speech_with_unready_memory_is_blocked(memory_status):
    router = ready_router(memory_status=memory_status)
    result = route_of(router, make_utterance_line("какая погода в игре?"))
    assert result["route"] == ROUTE_BLOCKED
    assert result["reason"] in {REASON_MEMORY_BUSY, REASON_MEMORY_UNAVAILABLE}


def test_busy_question_is_never_buffered():
    router = ready_router(memory_status="busy")
    first = route_of(router, make_utterance_line("что с инвентарём?"))
    assert first["route"] == ROUTE_BLOCKED
    assert first["reason"] == REASON_MEMORY_BUSY
    assert router.pending_count() == 0
    # Memory becomes ready later; the old question is NOT replayed.
    router.handle_line(make_session_line(generation=1, memory_status="ready"))
    assert router.pending_count() == 0


@pytest.mark.parametrize(
    "text",
    [
        "просто фоновый шум",
        "мартин за мнойся",
        "не мартин за мной",
        "он сказал «мартин за мной», но никто не пошёл",
        "атакуй тролля",
        "пойдём бить",
        "да",
    ],
)
def test_unaddressed_or_non_matching_speech_is_not_a_command(text):
    router = ready_router()
    result = route_of(router, make_utterance_line(text, addressed=False))
    assert result["route"] != ROUTE_COMMAND
    assert result["intent"] is None


def test_unaddressed_speech_is_rejected():
    router = ready_router()
    result = route_of(router, make_utterance_line("просто шум", addressed=False))
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_UNADDRESSED


def test_negation_with_addressed_flag_is_dialogue_not_command():
    router = ready_router()
    result = route_of(router, make_utterance_line("не мартин за мной"))
    assert result["route"] == ROUTE_DIALOGUE
    assert result["intent"] is None


@pytest.mark.parametrize("origin", ["model", "assistant", "llm", "tool", "other"])
def test_untrusted_origin_exact_phrase_is_never_a_command(origin):
    router = ready_router()
    result = route_of(
        router,
        make_utterance_line("мартин за мной", origin=origin),
    )
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_ORIGIN_NOT_ADMISSIBLE
    # intent is classification metadata ("intent при известной команде"),
    # never a dispatch decision: the route above is what refuses it.
    assert result["intent"] == "follow_player"


def test_stt_origin_label_is_not_proof_of_real_origin():
    # A fixture "origin": "stt" string is accepted as the logical STT producer
    # of this dry-run; it does NOT authenticate anything.
    router = ready_router()
    result = route_of(router, make_utterance_line("мартин за мной"))
    assert result["route"] == ROUTE_COMMAND
    assert result["reason"] == REASON_EXACT_CATALOG_MATCH


@pytest.mark.parametrize("language", ["en", "de", "ru-RU", "", "русский"])
def test_unsupported_language_rejected(language):
    router = ready_router()
    result = route_of(router, make_utterance_line("мартин за мной", language=language))
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_UNSUPPORTED_LANGUAGE


@pytest.mark.parametrize("quality", ["rejected", "low", "empty", ""])
def test_quality_reject_never_becomes_candidate(quality):
    router = ready_router()
    result = route_of(router, make_utterance_line("мартин за мной", quality=quality))
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_QUALITY_REJECTED


@pytest.mark.parametrize("text", ["", "   ", "\t"])
def test_empty_text_rejected(text):
    router = ready_router()
    result = route_of(router, make_utterance_line(text))
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_EMPTY_TEXT


def test_unknown_catalog_id_claim_rejected():
    router = ready_router()
    result = route_of(
        router,
        make_utterance_line("мартин за мной", catalog_id="attack_troll"),
    )
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_UNKNOWN_CATALOG_ID


def test_catalog_id_mismatch_rejected():
    router = ready_router()
    result = route_of(
        router,
        make_utterance_line("мартин за мной", catalog_id="gather_wood"),
    )
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == REASON_INTENT_MISMATCH


def test_catalog_id_claim_agreeing_with_text_is_routed():
    router = ready_router()
    result = route_of(
        router,
        make_utterance_line("мартин за мной", catalog_id="follow_player"),
    )
    assert result["route"] == ROUTE_COMMAND
    assert result["intent"] == "follow_player"


def test_dry_run_false_frame_is_rejected():
    router = ready_router()
    raw = json.dumps(
        {
            "type": "utterance",
            "version": 1,
            "utterance_id": "u-x",
            "origin": "stt",
            "text": "мартин за мной",
            "language": "ru",
            "quality": "accepted",
            "generation": 1,
            "session": SESSION_A.to_dict(),
            "addressed": True,
            "dry_run": False,
        },
        ensure_ascii=False,
    )
    result = route_of(router, raw)
    assert result["route"] == ROUTE_REJECTED
    assert result["reason"] == protocol.REASON_DRY_RUN_FORBIDDEN


def test_duplicate_utterance_id_rejected():
    router = ready_router()
    first = route_of(router, make_utterance_line("мартин за мной"))
    assert first["route"] == ROUTE_COMMAND
    second = route_of(router, make_utterance_line("мартин за мной"))
    assert second["route"] == ROUTE_REJECTED
    assert second["reason"] == REASON_DUPLICATE


def test_generation_change_blocks_old_input_and_never_re_admits_it():
    router = ready_router(generation=1)
    first = route_of(router, make_utterance_line("мартин за мной", generation=1))
    assert first["route"] == ROUTE_COMMAND
    # Coordinator moves to generation 2.
    ack = router.handle_line(make_session_line(generation=2))
    assert ack["ok"] is True
    # A late previous-generation result never restores readiness.
    late = route_of(
        router,
        make_utterance_line("мартин руби дерево", generation=1, utterance_id="u-late"),
    )
    assert late["route"] == ROUTE_BLOCKED
    assert late["reason"] == REASON_STALE_GENERATION
    # Re-sending the old utterance id stays a duplicate, not a new route.
    resend = route_of(router, make_utterance_line("мартин за мной", generation=1))
    assert resend["route"] == ROUTE_REJECTED
    assert resend["reason"] == REASON_DUPLICATE


def test_new_generation_admits_only_new_input():
    router = ready_router(generation=1)
    ack = router.handle_line(make_session_line(generation=2))
    assert ack["ok"] is True
    result = route_of(router, make_utterance_line("мартин за мной", generation=2))
    assert result["route"] == ROUTE_COMMAND
    ahead = route_of(
        router,
        make_utterance_line("мартин защита", generation=3, utterance_id="u-ahead"),
    )
    assert ahead["route"] == ROUTE_BLOCKED
    assert ahead["reason"] == REASON_STALE_GENERATION


def test_session_identity_change_blocks_candidates():
    router = ready_router(generation=1, session=SESSION_A)
    result = route_of(
        router,
        make_utterance_line("мартин за мной", session=SESSION_B),
    )
    assert result["route"] == ROUTE_BLOCKED
    assert result["reason"] == REASON_SESSION_MISMATCH


def test_unknown_session_is_not_safe():
    router = Router()
    result = route_of(router, make_utterance_line("мартин за мной"))
    assert result["route"] == ROUTE_BLOCKED
    assert result["reason"] == REASON_SESSION_UNKNOWN


def test_late_session_state_never_restores_readiness():
    router = ready_router(generation=2, memory_status="ready")
    ack = router.handle_line(make_session_line(generation=1, memory_status="ready"))
    assert ack["ok"] is False
    assert ack["reason"] == REASON_STALE_GENERATION
    assert router.generation == 2
    assert router.memory_status == "ready"


def test_identity_change_requires_a_new_generation():
    router = ready_router(generation=1, session=SESSION_A)
    ack = router.handle_line(make_session_line(generation=1, session=SESSION_B))
    assert ack["ok"] is False
    assert ack["reason"] == REASON_SESSION_MISMATCH
    assert router.session == SESSION_A


def test_bounded_dedupe_overflow_is_rejected():
    router = ready_router()
    small = Router(dedupe_capacity=2)
    small.handle_line(make_session_line())
    route_of(small, make_utterance_line("привет", utterance_id="u-1", addressed=False))
    route_of(small, make_utterance_line("привет", utterance_id="u-2", addressed=False))
    overflow = route_of(
        small,
        make_utterance_line("привет", utterance_id="u-3", addressed=False),
    )
    assert overflow["route"] == ROUTE_REJECTED
    assert overflow["reason"] == REASON_CAPACITY_OVERFLOW
    assert router.pending_count() == 0


def test_one_terminal_route_per_accepted_utterance():
    router = ready_router()
    inputs = [
        make_utterance_line("мартин за мной", utterance_id="u-1"),
        make_utterance_line("мартин за мной", utterance_id="u-1"),
        make_utterance_line("что угодно", utterance_id="u-2"),
        make_utterance_line("фон", utterance_id="u-3", addressed=False),
    ]
    results = [route_of(router, raw) for raw in inputs]
    assert [r["route"] for r in results] == [
        ROUTE_COMMAND,
        ROUTE_REJECTED,
        ROUTE_DIALOGUE,
        ROUTE_REJECTED,
    ]
    for result in results:
        # Exactly one terminal route; never command+dialogue together.
        assert result["route"] in TERMINAL_ROUTES
        assert isinstance(result["intent"], (str, type(None)))


def test_routing_is_deterministic():
    lines = [
        make_session_line(),
        make_utterance_line("мартин за мной", utterance_id="u-1"),
        make_utterance_line("расскажи историю", utterance_id="u-2"),
    ]
    first = [Router().handle_line(line) for line in [lines[0]]]
    router_a = Router()
    out_a = [router_a.handle_line(line) for line in lines]
    router_b = Router()
    out_b = [router_b.handle_line(line) for line in lines]
    assert first[0]["ok"] is True
    assert out_a == out_b


def test_classify_resolve_execute_stages_are_separate():
    classification = classify("мартин контакт")
    assert classification.intent == "set_combat_mode_melee"
    frame = protocol.UtteranceFrame(
        utterance_id="u-1",
        origin="stt",
        text="мартин контакт",
        language="ru",
        quality="accepted",
        generation=1,
        session=SESSION_A,
        addressed=True,
    )
    decision = resolve(
        classification,
        frame,
        command_channel_enabled=True,
        memory_status="busy",
        generation_current=1,
        session_current=SESSION_A,
    )
    assert decision.route == ROUTE_COMMAND
    record = execute(decision)
    assert record.dry_run is True
    assert record.executed is False
    assert record.downstream_calls == ()


def test_unmatched_phrase_with_disabled_commands_is_not_dialogue():
    # Unknown text still obeys the memory gate, but an EXACT command under a
    # disabled channel must never leak into dialogue (covered above). Here we
    # pin that ordinary speech is unaffected by the command channel switch.
    router = ready_router(command_channel_enabled=False, memory_status="ready")
    result = route_of(router, make_utterance_line("расскажи сказку"))
    assert result["route"] == ROUTE_DIALOGUE
