"""MARTIN-CREATURE-IDENTIFICATION-01 Stage B: catalog, stars, routes, warnings."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from martin_ai import creatures, dialogue_gui, factual_queries, unified_gui
from martin_live.event_reactions import (
    TARGET_ACQUIRED,
    ExtendedEventDetector,
    ReactionEngine,
    ReactionPolicy,
)

# --- catalog integrity and identification -----------------------------------


def test_every_entry_has_required_fields():
    for c in creatures.CREATURES:
        assert c.species_id and c.prefab_id and c.en_name and c.ru_name
        assert c.biomes and c.source and c.threat_ru
        assert c.game_version == creatures.GAME_VERSION_VERIFIED
        assert c.ru_verified in (True, False)
        assert c.naturally_starred in (True, False, None)
        assert len(c.aliases) >= 1


def test_greyling_never_confused_with_greydwarf():
    assert creatures.identify_by_name("Грейлинг").species_id == "greyling"
    assert creatures.identify_by_name("Грейдворф").species_id == "greydwarf"
    assert creatures.identify_by_name("Greyling").species_id == "greyling"
    assert creatures.identify_by_name("Greydwarf").species_id == "greydwarf"
    assert creatures.identify_by_prefab("Greyling").species_id == "greyling"
    assert creatures.identify_by_prefab("Greydwarf").species_id == "greydwarf"


def test_identification_is_exact_verified_alias_only():
    # Raw unlocalized token observed in a real /react payload (2026-11-27).
    assert creatures.identify_by_name("$enemy_greydwarf").species_id == "greydwarf"
    # Verified display form for Neck is "Никс" (observed), not a guess.
    assert creatures.identify_by_name("Никс").species_id == "neck"
    # No fuzzy matching: unknown and near-miss names stay UNKNOWN.
    assert creatures.identify_by_name("Грэй дварф") is None
    assert creatures.identify_by_name("Троллеик") is None
    assert creatures.identify_by_name("") is None
    assert creatures.identify_by_name(None) is None
    assert creatures.identify_by_name("Skeleton_Boar_Modded") is None


def test_prefab_lookup_cuts_instanced_suffix():
    # MartinBridge canonicalization truncates at '(' or ' '.
    assert creatures.identify_by_prefab("Greydwarf (clone)").species_id == "greydwarf"
    assert creatures.identify_by_prefab("Bjorn").species_id == "bear"


def test_unknown_prefab_stays_unknown():
    assert creatures.identify_by_prefab("ShapeshifterPrime") is None


# --- star rules ---------------------------------------------------------------


@pytest.mark.parametrize(
    "level,expected",
    [
        (0, 0),
        (1, 1),
        (2, 2),
        (None, None),
        (3, None),
        (-1, None),
        (True, None),
        ("1", None),
    ],
)
def test_stars_from_level_no_clamp_no_guess(level, expected):
    assert creatures.stars_from_level(level, None).stars == expected


def test_stars_conflict_with_never_starred_species_is_unknown():
    greyling = creatures.BY_SPECIES_ID["greyling"]
    assert creatures.stars_from_level(1, greyling.naturally_starred).stars is None
    # 0★ for a never-starred species is consistent.
    assert creatures.stars_from_level(0, greyling.naturally_starred).stars == 0


def test_multiplier_semantics_one_star_is_half_not_150_added():
    assert creatures.STAR_MULTIPLIERS[1] == (
        "x2",
        "x1.5",
        "вдвое больше максимального здоровья и наполовину выше базовый урон",
    )
    assert creatures.STAR_MULTIPLIERS[2] == (
        "x3",
        "x2",
        "втрое больше максимального здоровья и вдвое выше базовый урон",
    )


def test_current_health_is_not_maximum_health_in_rules():
    # The rules text speaks about MAXIMUM health only; it never derives an
    # instance's remaining HP, and never attributes world/multiplayer scaling.
    rules = creatures.StarsInfo(2).standard_rules_ru()
    assert "максимального здоровья" in rules
    assert "остат" not in rules and "игрок" not in rules and "мультиплеер" not in rules


# --- target descriptions (§7 examples) ---------------------------------------


def test_target_two_star_verified_matches_expected_wording():
    text = creatures.describe_target(
        {"has_target": True, "target_name": "Тролль"},
        stars=creatures.StarsInfo(2),
        species=creatures.BY_SPECIES_ID["troll"],
    )
    assert text == (
        "Моя текущая цель — двухзвёздный тролль. По стандартным правилам "
        "у него втрое больше максимального здоровья и вдвое выше базовый урон, "
        "чем у обычного."
    )


def test_target_species_known_stars_unknown():
    text = creatures.describe_target(
        {"has_target": True, "target_name": "Тролль"},
        species=creatures.BY_SPECIES_ID["troll"],
    )
    assert text == "Моя цель — тролль. Количество звёзд мне не передано."
    assert "нападает" not in text and "атакует" not in text


def test_target_stale_or_absent():
    assert creatures.describe_target({"has_target": False}) == (
        "Актуальных данных о цели сейчас нет."
    )
    assert creatures.describe_target({}) == "Актуальных данных о цели сейчас нет."
    assert creatures.describe_target(None) == "Актуальных данных о цели сейчас нет."


def test_target_name_only_unknown_species_no_invention():
    text = creatures.describe_target(
        {"has_target": True, "target_name": "Что-то модовое"}
    )
    assert "не известен" in text and "звёзд не передано" in text


def test_no_target_name_old_bridge():
    text = creatures.describe_target({"has_target": True})
    assert "имя не передано" in text
    assert "звёзд" in text


def test_hostility_three_way_split():
    # Species tendency / instance hostility / current attack are distinct.
    boar = creatures.BY_SPECIES_ID["boar"]
    state = creatures.hostile_state({}, boar)
    assert "обычно агрессивный вид" in state
    assert "враждебность этого экземпляра не установлена" in state
    assert "факт текущей атаки не установлен" in state
    # A tamed boar is never an enemy by species alone.
    unknown = creatures.hostile_state({}, None)
    assert "агрессивность вида не подтверждена" in unknown


def test_threat_is_qualitative_no_outcome_promise():
    for c in creatures.CREATURES:
        low = c.threat_ru.lower()
        assert "убьёт" not in low and "гарантированно" not in low
        assert "побежд" not in low


# --- deterministic question routes --------------------------------------------


def now_iso(**d) -> str:
    return (datetime.now(UTC) - timedelta(**d)).isoformat()


FACTS_TARGET = {
    "observed_at_utc": now_iso(),
    "health": 90.0,
    "max_health": 100.0,
    "telemetry": {
        "combat": {"has_target": True, "target_name": "Грейдворф", "in_combat": True}
    },
}
FACTS_NO_TARGET = {
    "observed_at_utc": now_iso(),
    "health": 90.0,
    "max_health": 100.0,
    "telemetry": {"combat": {"has_target": False, "target_name": None}},
}


@pytest.mark.parametrize(
    "phrase,intent",
    [
        ("Мартин, кто твоя цель?", "target_species"),
        ("что это за противник?", "target_species"),
        ("сколько у него звёзд?", "target_stars"),
        ("чем опасен двухзвёздный противник?", "star_rules_2"),
        ("чем опасен однозвездный противник", "star_rules_1"),
        ("что означают звёзды у противника?", "star_rules_any"),
    ],
)
def test_routes_classify(phrase, intent):
    assert factual_queries.classify(phrase) == intent


def test_target_species_route_answer_and_source():
    text = factual_queries.render("target_species", FACTS_TARGET)
    assert "грейдворф" in text.lower()
    assert "Количество звёзд мне не передано" in text
    assert "Источник: Bridge" in text


def test_target_stars_route_reports_missing_field():
    text = factual_queries.render("target_stars", FACTS_TARGET)
    assert "не передано" in text and "только имя цели" in text
    # Reference rules are stated as rules, not as an instance measurement.
    assert "стандартным" in text.lower() or "правила" in text.lower()


def test_star_rules_route_needs_no_target_and_denies_one():
    for facts in (FACTS_TARGET, FACTS_NO_TARGET):
        text = factual_queries.render("star_rules_2", facts)
        assert "втрое больше" in text and "вдвое выше" in text
        assert "текущая цель не подразумевается" in text
        assert "Источник: справочник" in text and "Bridge" not in text


def test_target_routes_stale_target_wording():
    text = factual_queries.render("target_species", FACTS_NO_TARGET)
    assert text.startswith("Актуальных данных о цели сейчас нет.")
    text = factual_queries.render("target_stars", FACTS_NO_TARGET)
    assert "Актуальных данных о цели сейчас нет." in text


def test_existing_routes_unaffected():
    assert factual_queries.classify("сколько у тебя здоровья") == "health"
    assert factual_queries.classify("есть ли у тебя цель") == "target"


# --- detector / warning chain -------------------------------------------------


class FakeCombat:
    encounter_state = "INACTIVE"

    def consume(self, view):
        return []


def v(seq, identity=(12, "w", "c"), observed=None):
    return SimpleNamespace(
        availability="CURRENT",
        snapshot=SimpleNamespace(identity=identity),
        sample_seq=seq,
        seq=seq,
        observed_at_utc=observed or datetime.now(UTC).isoformat(),
    )


def diag(combat):
    return {
        "companion": {
            "alive": True,
            "health": 100.0,
            "max_health": 100.0,
            "telemetry": {"combat": combat, "activity": {}},
        }
    }


def make_detector():
    d = ExtendedEventDetector(combat_detector=FakeCombat())
    d._combat = FakeCombat()
    return d


def test_target_acquired_fires_once_per_transition():
    d = make_detector()
    d.consume(v(1), diag({"has_target": False}))  # baseline
    evs = d.consume(v(2), diag({"has_target": True, "target_name": "Тролль"}))
    assert [e.event_type for e in evs] == [TARGET_ACQUIRED]
    assert evs[0].details["species_id"] == "troll"
    # Same target on next poll: no repeat warning (never per poll).
    assert d.consume(v(3), diag({"has_target": True, "target_name": "Тролль"})) == []
    # Target lost: silent.
    assert d.consume(v(4), diag({"has_target": False})) == []


def test_target_change_between_same_species_no_stale_data():
    d = make_detector()
    d.consume(v(1), diag({"has_target": True, "target_name": "Грейдворф"}))  # baseline
    evs = d.consume(v(2), diag({"has_target": True, "target_name": "Грейлинг"}))
    assert len(evs) == 1
    assert evs[0].details["species_id"] == "greyling"
    assert evs[0].details["target_name"] == "Грейлинг"


def test_unknown_species_never_warns():
    d = make_detector()
    d.consume(v(1), diag({"has_target": False}))
    assert d.consume(v(2), diag({"has_target": True, "target_name": "Мод-зверь"})) == []
    # Unknown has_target (no telemetry) changes nothing.
    d2 = make_detector()
    d2.consume(v(1), diag({}))
    assert d2.consume(v(2), diag({"has_target": True})) == []


def test_identity_change_resets_target_baseline():
    d = make_detector()
    d.consume(
        v(1, identity=(1, "w1", "c1")),
        diag({"has_target": True, "target_name": "Тролль"}),
    )
    d.consume(
        v(2, identity=(1, "w1", "c1")),
        diag({"has_target": True, "target_name": "Тролль"}),
    )
    # New world: first sighting establishes a baseline silently, then fires
    # once per transition — the old target is never carried over.
    assert (
        d.consume(
            v(1, identity=(2, "w2", "c2")),
            diag({"has_target": True, "target_name": "Тролль"}),
        )
        == []
    )


def test_engine_emits_rendered_line_for_target_acquired():
    engine = ReactionEngine(combat_detector=FakeCombat())
    engine.detector = make_detector()
    engine.policy = ReactionPolicy()
    engine.observe(v(1), diag({"has_target": False}))
    reqs = engine.observe(v(2), diag({"has_target": True, "target_name": "Тролль"}))
    assert len(reqs) == 1
    assert reqs[0]["event"]["type"] == TARGET_ACQUIRED
    assert reqs[0]["rendered"] == (
        "Моя цель — тролль. Количество звёзд мне не передано."
    )


def panel(binding=None):
    p = unified_gui.Panel.__new__(unified_gui.Panel)
    p.closing = p.restarting = False
    p.mode = "dialogue"
    p.admitted = None
    p.turn = None
    p.audio = Mock()
    p.sync_audio = Mock()
    p.binding = binding or {
        "world_uid": "w",
        "session_epoch": "12",
        "companion_id": "c",
    }
    p.pending_turn = False
    p.react_turn = None
    p.voice_hold = False
    p.voice_hold_at = 0.0
    p.memory_generation = 1
    p.audio_generation = 1
    p.writes = []
    p.said = []
    p.sent = []
    p.write = p.writes.append
    p.say = lambda who, msg: p.said.append((who, msg))
    p.admission = Mock()
    p.game_context_status = Mock()
    p.voice = Mock()
    p.start_ticket = 0
    p.error_code = ""
    p.stt_state = "off"
    p.cancel_reason = ""
    p.generation = 0
    p.phase_history = []
    p.history_text = Mock()
    return p


def test_warning_frame_forwards_rendered_without_extra_fields(monkeypatch):
    def fake_send(self, text):
        self.sent.append(text)
        self.turn = f"turn-{len(self.sent)}"
        self.mode = "command" if text.startswith("/") else "busy"
        return True

    monkeypatch.setattr(dialogue_gui.Panel, "send", fake_send)
    p = panel()
    frame = {
        "stage": "game_event",
        "digest": [],
        "rendered": "Моя цель — тролль. Количество звёзд мне не передано.",
        # AUDIT-REREMEDIATION (R2/R3): the real worker attaches capture
        # provenance; the panel forwards it plus a correlation token.
        "capture_generation": 0,
        "captured_at_utc": datetime.now(UTC).isoformat(),
        "event": {
            "event_id": "e-t",
            "type": TARGET_ACQUIRED,
            "details": {"target_name": "Тролль", "species_id": "troll"},
            "observed_at_utc": datetime.now(UTC).isoformat(),
            "world_uid": "w",
            "session_epoch": 12,
            "companion_id": "c",
        },
    }
    assert p.forward_game_event(frame)
    payload = json.loads(p.sent[0][len("/react ") :])
    assert payload["rendered"] == frame["rendered"]
    assert payload["type"] == TARGET_ACQUIRED
    assert payload["event_id"] == "e-t"
    assert payload["capture_generation"] == 0
    assert payload["correlation"] == "e-t"


def test_child_validate_event_rejects_foreign_before_echo(tmp_path):
    from martin_ai.chasm_dialogue import PersistentDialogue
    from martin_ai.chasm_memory_policy import HomeError, Identity
    from martin_ai.chasm_memory_store import MemoryHomes

    homes = MemoryHomes(tmp_path)
    identity = Identity("world", "npc")
    homes.initialize(identity)
    bridge = Mock()
    bridge.current_details.return_value = (("world", 7, "npc"), "ctx", {}, False)
    d = PersistentDialogue(homes, identity, bridge, None)
    good = {
        "event_id": "e1",
        "observed_at_utc": datetime.now(UTC).isoformat(),
        "world_uid": "world",
        "session_epoch": 7,
        "companion_id": "npc",
    }
    assert d.validate_event(good) == ("world", "7", "npc")
    with pytest.raises(HomeError, match="event_identity_mismatch"):
        d.validate_event(dict(good, world_uid="other"))
    with pytest.raises(HomeError, match="event_expired"):
        d.validate_event(
            dict(
                good,
                observed_at_utc=(datetime.now(UTC) - timedelta(hours=2)).isoformat(),
            )
        )
