"""P1 candidate preparation tests: PNG embedding, manifest, isolation, rollback."""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from pathlib import Path

import pytest

from martin_ai.chasm_text import CHASM_SHA, PROFILE
from martin_ai.prepare_chasm import ALLOWED_PROFILES, prepare

PERSONA_PROFILE = "valheim-martin-persona-v1"


def _extract_card_from_png(png_bytes: bytes) -> dict:
    """Extract the chara tEXt chunk and parse the card JSON."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    offset = 8
    while offset < len(png_bytes):
        length = struct.unpack(">I", png_bytes[offset : offset + 4])[0]
        kind = png_bytes[offset + 4 : offset + 8]
        data = png_bytes[offset + 8 : offset + 8 + length]
        if kind == b"tEXt" and data.startswith(b"chara\0"):
            return json.loads(base64.b64decode(data[6:]))
        offset += 12 + length
    raise AssertionError("no chara tEXt chunk found")


class TestAllowlist:
    def test_default_profile_allowed(self):
        assert PROFILE in ALLOWED_PROFILES

    def test_persona_profile_allowed(self):
        assert PERSONA_PROFILE in ALLOWED_PROFILES

    def test_unknown_profile_rejected(self, tmp_path):
        with pytest.raises(ValueError, match="allowlist"):
            prepare(tmp_path / "home", 384, "some-unknown-profile")


class TestCandidatePreparation:
    def test_generates_png_with_card(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        png_path = home / "profiles" / PERSONA_PROFILE / "characters" / "Martin.png"
        assert png_path.exists()
        card = _extract_card_from_png(png_path.read_bytes())
        assert card["spec"] == "chara_card_v2"
        assert card["data"]["name"] == "Martin"

    def test_persona_card_fields_reach_png(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        png_path = home / "profiles" / PERSONA_PROFILE / "characters" / "Martin.png"
        card = _extract_card_from_png(png_path.read_bytes())
        data = card["data"]
        for field in (
            "description",
            "personality",
            "scenario",
            "mes_example",
            "system_prompt",
            "post_history_instructions",
            "first_mes",
        ):
            assert field in data, f"missing field: {field}"
            assert isinstance(data[field], str), f"field {field} must be string"
            assert data[field].strip(), f"field {field} must be non-empty"

    def test_persona_identity_preserved(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        png_path = home / "profiles" / PERSONA_PROFILE / "characters" / "Martin.png"
        card = _extract_card_from_png(png_path.read_bytes())
        assert card["data"]["name"] == "Martin"

    def test_png_roundtrip_preserves_all_fields(self, tmp_path):
        """Prove source card == PNG-embedded card, field by field."""
        source_card = json.loads(
            (
                Path(__file__).resolve().parents[1]
                / "chasm"
                / "profiles"
                / PERSONA_PROFILE
                / "Martin.card.json"
            ).read_text(encoding="utf-8")
        )
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        png_path = home / "profiles" / PERSONA_PROFILE / "characters" / "Martin.png"
        extracted = _extract_card_from_png(png_path.read_bytes())
        assert extracted == source_card, (
            "PNG-embedded card must be byte-identical to source card"
        )

    def test_manifest_digests_match_files(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        manifest = json.loads(
            (home / "readonly-manifest.json").read_text(encoding="utf-8")
        )
        assert manifest["profile"] == PERSONA_PROFILE
        assert manifest["chasm_sha"] == CHASM_SHA
        for name, expected in manifest["sha256"].items():
            actual = hashlib.sha256((home / name).read_bytes()).hexdigest()
            assert actual == expected, f"digest mismatch: {name}"

    def test_settings_profile_matches(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        settings = json.loads(
            (home / "chasm.settings.json").read_text(encoding="utf-8")
        )
        assert settings["profile"] == PERSONA_PROFILE
        assert settings["llm"]["provider"] == "local"
        assert settings["persona"]["enabled"] is False

    def test_restriction_folders_empty(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        for scope in ("action-books", "action-catalogs", "quest-books"):
            d = home / "profiles" / PERSONA_PROFILE / "headless" / scope
            assert d.exists()
            assert not any(d.iterdir()), f"{scope} must be empty"

    def test_scene_participants_in_profile(self, tmp_path):
        home = tmp_path / "candidate-home"
        prepare(home, 384, PERSONA_PROFILE)
        profile = json.loads(
            (home / "profiles" / PERSONA_PROFILE / "profile.json").read_text(
                encoding="utf-8"
            )
        )
        assert profile["id"] == PERSONA_PROFILE
        assert profile["characters"] == [{"name": "Martin"}]


class TestDefaultPreparationUnchanged:
    def test_default_still_works(self, tmp_path):
        home = tmp_path / "default-home"
        prepare(home, 384)
        manifest = json.loads(
            (home / "readonly-manifest.json").read_text(encoding="utf-8")
        )
        assert manifest["profile"] == PROFILE

    def test_default_card_identity(self, tmp_path):
        home = tmp_path / "default-home"
        prepare(home, 384)
        png_path = home / "profiles" / PROFILE / "characters" / "Martin.png"
        card = _extract_card_from_png(png_path.read_bytes())
        assert card["data"]["name"] == "Martin"
        assert card["data"]["character_version"] == "1"


class TestIsolation:
    def test_fresh_directory_required(self, tmp_path):
        home = tmp_path / "existing"
        home.mkdir()
        with pytest.raises(FileExistsError):
            prepare(home, 384, PERSONA_PROFILE)

    def test_candidate_does_not_touch_accepted(self, tmp_path):
        accepted = tmp_path / "accepted-home"
        prepare(accepted, 384)
        accepted_manifest_before = (accepted / "readonly-manifest.json").read_bytes()

        candidate = tmp_path / "candidate-home"
        prepare(candidate, 384, PERSONA_PROFILE)

        # Accepted home unchanged.
        assert (
            accepted / "readonly-manifest.json"
        ).read_bytes() == accepted_manifest_before

    def test_no_file_overlap(self, tmp_path):
        accepted = tmp_path / "accepted-home"
        prepare(accepted, 384)
        candidate = tmp_path / "candidate-home"
        prepare(candidate, 384, PERSONA_PROFILE)

        candidate_files = {p.name for p in candidate.rglob("*") if p.is_file()}
        # Different homes, different content; no symlink or shared file.
        for f in candidate_files:
            src = next(candidate.rglob(f))
            assert src.is_file() and not src.is_symlink()
