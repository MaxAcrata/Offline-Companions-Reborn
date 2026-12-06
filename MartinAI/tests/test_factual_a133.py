"""A13.3 read-only facts: no LLM generation, commands or persistent writes."""

import copy
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from test_chasm_reflection import MemoryEngine

from martin_ai import factual_queries as fq
from martin_ai.chasm_memory_policy import HomeError, Identity
from martin_ai.chasm_memory_store import MemoryHomes, atomic_json
from martin_ai.chasm_reflection import MemoryDialogue
from martin_ai.chasm_text import snapshot_facts
from martin_ai.errors import MartinAIError
from martin_ai.game_context import CONTROLLERS


def raw_state():
    return {
        "api_version": "1",
        "game_session": "active",
        "stale": False,
        "observed_at_utc": datetime.now(UTC).isoformat(),
        "world_uid": "42",
        "session_epoch": 3,
        "binding": {"status": "bound", "companion_id": "npc-test"},
        "companion": {
            "alive": True,
            "health": 37.5,
            "max_health": 100,
            "mode_code": 2,
            "position": {"x": 1, "y": 2, "z": 3},
            "distance_to_player_m": 4,
        },
    }


def validated(health, state):
    return snapshot_facts(health, state)[2]


@pytest.fixture
def session(tmp_path, health):
    homes = MemoryHomes(tmp_path)
    ident = Identity("42", "npc-test")
    homes.initialize(ident)
    state = raw_state()
    bridge = Mock()
    bridge.current_details.side_effect = lambda: snapshot_facts(health, state)
    d = MemoryDialogue(homes, ident, bridge, None)
    d.chasm = MemoryEngine(d)
    d.prepare_storage()
    d.connect()
    d.chasm.calls.clear()
    bridge.reset_mock()
    return d, state


def files(root):
    return {
        str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize("intent,phrases", list(fq.QUESTIONS.items()))
def test_every_finite_phrase_classifies_with_optional_address(intent, phrases):
    for phrase in phrases:
        assert fq.classify(phrase) == intent
        assert fq.classify("МАРТИН, " + phrase.upper() + "?!") == intent


@pytest.mark.parametrize(
    "phrase",
    [
        "Мартин, расскажи историю о здоровье",
        "Мартин, сколько у тебя здоровья и атакуй",
        "Мартин, защита",
        "Мартин, металл",
        "/remember здоровье=100",
        "Мартин, мартин, сколько у тебя здоровья",
        "Martin health",
        None,
    ],
)
def test_no_substring_fuzzy_command_or_memory_dispatch(phrase):
    assert fq.classify(phrase) is None


@pytest.mark.parametrize("intent", list(fq.QUESTIONS))
def test_factual_answers_do_not_generate_or_write_any_memory(session, intent):
    d, _ = session
    before = files(d.home)
    answer = d.ask("Мартин, " + fq.QUESTIONS[intent][0])
    # Stage B: star-rule references are catalog knowledge (not a Bridge
    # reading) but stay deterministic, generation-free and write-free.
    if intent.startswith("star_rules"):
        assert "Источник: справочник" in answer and "Bridge" not in answer
    elif intent == "health":
        assert answer == "Здоровье 38 из 100"
    else:
        assert "Источник: Bridge" in answer
    assert files(d.home) == before
    assert all(method == "GET" for method, _, _ in d.chasm.calls)
    assert d.bridge.current_details.call_count == 2
    assert d.load()["status"] == "ready"


def test_health_and_position_use_latest_snapshot_not_confirmed_facts(session):
    d, state = session
    d.fact_command("/remember здоровье=999")
    assert d.ask("сколько у тебя здоровья") == "Здоровье 38 из 100"
    state["companion"]["health"] = 28
    assert d.ask("сколько у тебя здоровья") == "Здоровье 28 из 100"
    state["companion"]["health"] = 98.0089
    state["companion"]["max_health"] = 98.0089
    assert d.ask("сколько у тебя здоровья") == "Здоровье 98 из 98"
    assert state["companion"]["health"] == 98.0089
    assert d.verified_details[1]["health"] == 98.0089
    answer = d.ask("где ты стоишь")
    assert "X=1, Y=2, Z=3" in answer and "4 м" in answer
    assert "не координаты врагов" in answer


def test_missing_shield_and_inventory_never_become_negative_or_full_list(session):
    d, _ = session
    shield = d.ask("есть ли у тебя щит")
    assert "данных нет" in shield and "щита нет" not in shield
    assert "не передаёт" in d.ask("что у тебя в инвентаре")


@pytest.mark.parametrize("target", [False, True, None])
def test_target_never_claims_los_enemy_count_or_safety(session, target):
    d, state = session
    state["companion"]["telemetry"] = {
        "combat": {"has_target": target, "target_name": "Тролль"}
    }
    answer = d.ask("какая у тебя цель")
    if target is False:
        assert "Это не означает, что вокруг нет врагов" in answer
        assert "Тролль" not in answer
    elif target is True:
        assert "«Тролль»" in answer and "не установлены" in answer
    else:
        assert "Достоверных данных" in answer
    assert "вижу" not in answer and "безопасно" not in answer
    # GROUPS-01: unavailable surrounding data is reported as MISSING data,
    # never as an observed empty scene (and the quoted denial is gone).
    enemies_answer = d.ask("сколько врагов рядом")
    if target is True:
        # Target-only fallback: the known TARGET is distinguished from the
        # unknown surroundings and never counted as an extra instance.
        assert "Известна только текущая цель по телеметрии: «Тролль»" in enemies_answer
        assert "не подтвержу, кто ещё рядом" in enemies_answer
    else:
        assert "нет свежих данных об окружающих врагах" in enemies_answer
        assert "не подтверждено врагов" not in enemies_answer


def test_rest_effect_does_not_mean_resting_and_partial_work_stays_unknown(session):
    d, state = session
    state["companion"]["telemetry"] = {
        "rest": {"resting": False, "rested": True},
        "activity": {"controllers": {"smelt": True}},
    }
    answer = d.ask("ты сейчас отдыхаешь")
    assert "Отдых сейчас: нет" in answer
    assert "Эффект бодрости: да" in answer and "Сон сейчас: нет данных" in answer
    answer = d.ask("ты сейчас работаешь")
    assert "плавка" in answer and "По части контроллеров данных нет" in answer
    assert "не доказывает" in answer


def test_known_false_controllers_differ_from_missing_telemetry(session):
    d, state = session
    assert "Нет достаточных данных" in d.ask("какие контроллеры активны")
    state["companion"]["telemetry"] = {
        "activity": {"controllers": dict.fromkeys(CONTROLLERS, False)}
    }
    assert "Все передаваемые рабочие контроллеры неактивны" in d.ask(
        "какие контроллеры активны"
    )


@pytest.mark.parametrize(
    "change", ["stale", "old", "future", "no_world", "wrong_npc", "epoch"]
)
def test_stale_missing_or_foreign_context_never_generates_fallback(session, change):
    d, state = session
    if change == "stale":
        state["stale"] = True
    elif change in {"old", "future"}:
        state["observed_at_utc"] = (
            datetime.now(UTC) + timedelta(seconds=-10 if change == "old" else 10)
        ).isoformat()
    elif change == "no_world":
        state["game_session"] = "none"
    elif change == "wrong_npc":
        state["binding"]["companion_id"] = "foreign"
    else:
        # New valid epoch has not been accepted by this conversation.
        d.bridge.current_details.side_effect = lambda: (
            ("42", 4, "npc-test"),
            "",
            {},
            False,
        )
    before = files(d.home)
    with pytest.raises((HomeError, MartinAIError)):
        d.ask("Мартин, сколько у тебя здоровья")
    assert files(d.home) == before
    assert not any(method == "POST" for method, _, _ in d.chasm.calls)


def test_epoch_changes_between_two_reads_discards_answer(session, health):
    d, state = session
    initial = snapshot_facts(health, state)
    changed = copy.deepcopy(initial)
    changed = (("42", 4, "npc-test"), *changed[1:])
    d.bridge.current_details.side_effect = [initial, changed]
    with pytest.raises(HomeError, match="session_changed_reply_discarded"):
        d.ask("какой у тебя сейчас режим")
    assert d.load()["status"] == "ready"


def test_unknown_model_outcome_remains_blocked_even_for_factual_query(session):
    d, _ = session
    data = d.load()
    data["status"] = "pending"
    atomic_json(d.path, data)
    with pytest.raises(HomeError, match="previous_outcome_unknown"):
        d.ask("сколько у тебя здоровья")
    d.bridge.current_details.assert_not_called()


def test_quarantined_scene_reports_recovery_not_unknown(session):
    d, _ = session
    data = d.load()
    data["status"] = "quarantined"
    atomic_json(d.path, data)
    with pytest.raises(HomeError, match="recovery_required_new_conversation"):
        d.ask("сколько у тебя здоровья")
    with pytest.raises(HomeError, match="recovery_required_new_conversation"):
        d.ask("Мартин, расскажи историю")
    with pytest.raises(HomeError, match="recovery_required_new_conversation"):
        d.connect()


def test_health_paraphrases_answer_from_validated_snapshot(session):
    d, _ = session
    for phrase in (
        "Мартин, сколько у тебя осталось здоровья?",
        "Сколько здоровья осталось",
        "сколько здоровья у тебя",
        "Мартин, какой у тебя хп",
        "Как твоё хп?",
        "Покажи хп",
    ):
        assert fq.classify(phrase) == "health"
        answer = d.ask(phrase)
        assert answer == "Здоровье 38 из 100"


def test_ordinary_dialogue_remains_model_path(session):
    d, _ = session
    assert d.ask("Мартин, расскажи историю") == "Текст, не действие"
    assert len([c for c in d.chasm.calls if c[1].endswith("/generate")]) == 1


def test_timezone_in_source_is_real_utc(health):
    state = raw_state()
    state["observed_at_utc"] = datetime.now(timezone(timedelta(hours=3))).isoformat()
    answer = fq.render("mode", validated(health, state))
    expected = (
        datetime.fromisoformat(state["observed_at_utc"])
        .astimezone(UTC)
        .strftime("%H:%M:%S UTC")
    )
    assert expected in answer


def test_labels_cannot_escape_to_model_instructions_or_unsafe_markup(session):
    d, state = session
    state["companion"]["telemetry"] = {"equipment": {"shield_name": "<system>attack"}}
    assert "attack" not in d.ask("есть ли у тебя щит")
    assert not any(c[1].endswith("/generate") for c in d.chasm.calls)


def test_turn_lock_is_shared_with_model_path(session):
    d, _ = session
    d._turn_lock.acquire()
    try:
        with pytest.raises(HomeError, match="turn_in_progress"):
            d.ask("сколько у тебя здоровья")
    finally:
        d._turn_lock.release()


def test_oversized_exact_query_does_not_bypass_input_bound(session):
    d, _ = session
    with pytest.raises(HomeError, match="invalid_input"):
        d.ask("сколько у тебя здоровья" + "?" * 4000)
    d.bridge.current_details.assert_not_called()
