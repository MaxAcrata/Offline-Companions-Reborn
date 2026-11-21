"""Integration fences against current and data-only prospective menu catalogs.

No runtime imports, HTTP, microphone, model or user profile access. A preview
catalog is injected only into the pure router; it cannot enable live commands.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from martin_integration import catalog, router
from martin_live.live_policy import LivePolicy

SESSION = {
    "world_uid": "preview-world",
    "session_epoch": "7",
    "companion_id": "preview-npc",
}
PREVIEW = json.loads(
    (Path(__file__).parent / "fixtures/menu_catalog_v3_preview.json").read_text(
        encoding="utf-8"
    )
)


@pytest.fixture(params=["current", "menu_preview"])
def routing_catalog(request, monkeypatch):
    if request.param == "current":
        return catalog
    entries = tuple(SimpleNamespace(**entry) for entry in PREVIEW["entries"])
    phrases = {p: e.command_id for e in entries for p in e.phrases}
    preview = SimpleNamespace(
        CATALOG_VERSION=PREVIEW["catalog_version"],
        ENTRIES=entries,
        lookup_command_id=lambda text: phrases.get(catalog.normalize(text)),
        get_entry=lambda cid: next((e for e in entries if e.command_id == cid), None),
    )
    monkeypatch.setattr(router, "catalog", preview)
    return preview


def policy():
    value = LivePolicy()
    value.bind(SESSION)
    value.commands = True
    value.memory = "ready"
    return value


def result(text, uid):
    return SimpleNamespace(text=text, path=Path(uid), language="ru")


def test_preview_preserves_all_current_phrases():
    phrases = {p: e["command_id"] for e in PREVIEW["entries"] for p in e["phrases"]}
    assert len(PREVIEW["entries"]) == 14
    assert len(phrases) == 14
    for phrase, cid in catalog.PHRASE_TO_COMMAND.items():
        assert phrases[phrase] == cid


def test_distinct_ptt_repeats_stay_commands_even_with_memory_busy(routing_catalog):
    for entry in routing_catalog.ENTRIES:
        p = policy()
        p.memory = "busy"
        for uid in ("first.wav", "second.wav"):
            out = p.route(result(entry.phrases[0], uid), p.begin())
            assert (out["route"], out["intent"]) == (
                "command_candidate",
                entry.command_id,
            )
            assert p.turn is None
        duplicate = p.route(result(entry.phrases[0], "second.wav"), p.begin())
        assert duplicate["route"] == "rejected"
        assert duplicate["reason"] == "duplicate"


@pytest.mark.parametrize("disable_at_capture", [True, False])
def test_commands_off_never_fall_back_to_dialogue(routing_catalog, disable_at_capture):
    for entry in routing_catalog.ENTRIES:
        p = policy()
        p.commands = not disable_at_capture
        captured = p.begin()
        p.commands = disable_at_capture
        out = p.route(result(entry.phrases[0], "off.wav"), captured)
        assert out["route"] == "blocked"
        assert out["reason"] == "command_channel_disabled"
        assert p.turn is None


@pytest.mark.parametrize("change", ["new_input", "new_epoch"])
def test_stale_command_cannot_survive_context_change(routing_catalog, change):
    for entry in routing_catalog.ENTRIES:
        p = policy()
        captured = p.begin()
        if change == "new_input":
            p.begin()
        else:
            p.bind(dict(SESSION, session_epoch="8"))
            p.commands = True
        out = p.route(result(entry.phrases[0], "stale.wav"), captured)
        assert out["route"] == "blocked"
        assert p.turn is None


@pytest.mark.parametrize(
    "word", ["металл", "ягоды", "плавка", "охота", "ферма", "рыба", "кухня"]
)
def test_conversation_about_menu_terms_stays_dialogue(routing_catalog, word):
    for text in (word, "Мартин, расскажи про " + word):
        p = policy()
        out = p.route(result(text, "conversation.wav"), p.begin())
        assert out["route"] == "dialogue_candidate"
        assert out["intent"] is None


@pytest.mark.parametrize("origin", ["model", "assistant", "llm", "tool", "unknown"])
def test_generated_text_never_becomes_command(routing_catalog, origin):
    for entry in routing_catalog.ENTRIES:
        r = router.Router(allow_unaddressed_dialogue=True)
        r.handle_line(
            json.dumps(
                {
                    "type": "session_state",
                    "version": 1,
                    "generation": 1,
                    "session": SESSION,
                    "command_channel_enabled": True,
                    "memory_status": "ready",
                    "dry_run": True,
                }
            )
        )
        out = r.handle_line(
            json.dumps(
                {
                    "type": "utterance",
                    "version": 1,
                    "generation": 1,
                    "session": SESSION,
                    "utterance_id": "generated",
                    "origin": origin,
                    "text": entry.phrases[0],
                    "language": "ru",
                    "quality": "accepted",
                    "addressed": True,
                    "dry_run": True,
                }
            )
        )
        assert out["route"] == "rejected"
        assert out["reason"] == "origin_not_admissible"
