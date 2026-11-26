"""Tests for persona_speech: display/spoken/rejection contract and speech prep."""

from __future__ import annotations

from martin_ai.persona_speech import (
    Decision,
    RejectedTurnTracker,
    SpeechResult,
    detect_sensitive,
    has_unverified_action_claim,
    has_unverified_state_claim,
    prepare_speech,
    process_reply,
    spoken_for_display,
)


class TestDecisions:
    def test_accepted_normal(self):
        r = process_reply("Привет, как дела?", turn_id="t1")
        assert r.decision == Decision.ACCEPTED
        assert r.display == "Привет, как дела?"
        assert r.spoken is not None
        assert r.turn_id == "t1"

    def test_cancelled_stale(self):
        r = process_reply("Привет", turn_id="t1", cancelled=True)
        assert r.decision == Decision.CANCELLED_STALE
        assert r.display == ""
        assert r.spoken is None

    def test_empty_rejected_incomplete(self):
        r = process_reply("", turn_id="t1")
        assert r.decision == Decision.REJECTED_INCOMPLETE
        assert r.spoken is None

    def test_whitespace_rejected_incomplete(self):
        r = process_reply("   \n  ", turn_id="t1")
        assert r.decision == Decision.REJECTED_INCOMPLETE


class TestSensitiveDetection:
    def test_api_key_detected(self):
        assert detect_sensitive("api_key=sk-abc123def456ghi789jkl012mno345pqr678stu")

    def test_token_detected(self):
        assert detect_sensitive("token: abcdefghijklmnopqrstuvwxyz0123456789ABCD")

    def test_normal_text_clean(self):
        assert not detect_sensitive("Привет, как дела?")

    def test_ordinary_word_not_secret(self):
        assert not detect_sensitive("У меня есть ключ от двери")


class TestSensitiveRejection:
    def test_sensitive_quarantined(self):
        r = process_reply("api_key=sk-abc123def456ghi789jkl012mno345pqr678stu")
        assert r.decision == Decision.REJECTED_SENSITIVE
        assert "api_key" not in r.display
        assert r.spoken is None


class TestActionClaimGuard:
    def test_direct_action_claim(self):
        assert has_unverified_action_claim("Я атаковал тролля")

    def test_negation_preserved(self):
        assert not has_unverified_action_claim("Я не атаковал тролля")

    def test_negation_not_attack(self):
        assert not has_unverified_action_claim("Не буду атаковать")

    def test_hypothetical_safe(self):
        assert not has_unverified_action_claim("Если бы я атаковал, было бы плохо")

    def test_quotation_safe(self):
        assert not has_unverified_action_claim('Цитирую: "Я атаковал тролля"')

    def test_fiction_safe(self):
        assert not has_unverified_action_claim("В сказке герой убил дракона")

    def test_proposal_safe(self):
        assert not has_unverified_action_claim("Может, я атакую тролля?")

    def test_no_action_word(self):
        assert not has_unverified_action_claim("Как дела?")


class TestStateClaimGuard:
    def test_direct_state_claim(self):
        assert has_unverified_state_claim("Я вижу врага")

    def test_negation_preserved(self):
        assert not has_unverified_state_claim("Я не вижу врагов")

    def test_hypothetical_safe(self):
        assert not has_unverified_state_claim("Если бы я был здоров...")

    def test_no_state_word(self):
        assert not has_unverified_state_claim("Как дела?")


class TestActionClaimRejection:
    def test_action_claim_quarantined(self):
        r = process_reply("Я атаковал тролля")
        assert r.decision == Decision.REJECTED_UNVERIFIED_CLAIM
        assert "атаковал" not in r.display
        assert r.spoken is None

    def test_negation_not_rejected(self):
        r = process_reply("Я не атаковал тролля")
        assert r.decision == Decision.ACCEPTED


class TestSpeechPreparation:
    def test_plain_russian(self):
        spoken, reason = prepare_speech("Привет, как дела?")
        assert spoken is not None
        assert reason is None
        assert "Привет" in spoken

    def test_code_block_removed(self):
        spoken, reason = prepare_speech("Вот код: ```python print(1)``` Готово.")
        assert spoken is not None
        assert "print" not in spoken
        assert "Готово" in spoken

    def test_url_removed(self):
        spoken, reason = prepare_speech("Смотри https://example.com/page там")
        assert spoken is not None
        assert "https" not in spoken
        assert "там" in spoken

    def test_markup_removed(self):
        spoken, reason = prepare_speech("Это **жирный** текст")
        assert spoken is not None
        assert "**" not in spoken
        assert "жирный" in spoken

    def test_stage_direction_removed(self):
        spoken, reason = prepare_speech("*вздыхает* Пора идти")
        assert spoken is not None
        assert "вздыхает" not in spoken
        assert "Пора" in spoken

    def test_negation_preserved(self):
        spoken, reason = prepare_speech("Я не буду атаковать")
        assert spoken is not None
        assert "не буду" in spoken

    def test_number_formatted(self):
        spoken, reason = prepare_speech("У меня 50 HP")
        assert spoken is not None
        assert "пятьдесят" in spoken

    def test_empty_after_cleanup(self):
        spoken, reason = prepare_speech("```code```")
        assert spoken is None
        assert reason == "empty_after_cleanup"

    def test_meaning_preserved(self):
        spoken, _ = prepare_speech("Тролль не атаковал, он 5 метров от нас")
        assert spoken is not None
        assert "не атаковал" in spoken
        assert "пять" in spoken


class TestProcessReplyAccepted:
    def test_normal_reply(self):
        r = process_reply("Пауза — тоже часть похода.")
        assert r.decision == Decision.ACCEPTED
        assert r.display == "Пауза — тоже часть похода."
        assert r.spoken is not None

    def test_speech_skipped_on_empty(self):
        r = process_reply("```only code```")
        assert r.decision == Decision.SPEECH_SKIPPED
        assert r.display == "```only code```"
        assert r.spoken is None
        assert r.speech_reason is not None


class TestRejectedTurnTracker:
    def test_record_and_check(self):
        tracker = RejectedTurnTracker()
        tracker.record("t1", "sensitive")
        assert tracker.is_rejected("t1")
        assert tracker.reason("t1") == "sensitive"

    def test_not_rejected(self):
        tracker = RejectedTurnTracker()
        assert not tracker.is_rejected("t2")

    def test_empty_turn_id_ignored(self):
        tracker = RejectedTurnTracker()
        tracker.record("", "sensitive")
        assert len(tracker) == 0

    def test_clear(self):
        tracker = RejectedTurnTracker()
        tracker.record("t1", "sensitive")
        tracker.clear()
        assert len(tracker) == 0

    def test_no_secrets_in_reasons(self):
        tracker = RejectedTurnTracker()
        tracker.record("t1", "rejected_sensitive")
        assert "api_key" not in tracker.reason("t1")
        assert "token" not in tracker.reason("t1")


class TestSeparationOfLayers:
    def test_raw_not_in_quarantined_display(self):
        secret = "api_key=sk-abc123def456ghi789jkl012mno345pqr678stu"
        r = process_reply(secret)
        assert secret not in r.display
        assert r.spoken is None

    def test_raw_not_in_claim_display(self):
        claim = "Я атаковал тролля и передал меч"
        r = process_reply(claim)
        assert claim not in r.display
        assert r.spoken is None

    def test_display_preserved_for_accepted(self):
        text = "Пауза — тоже часть похода."
        r = process_reply(text)
        assert r.display == text

    def test_spoken_differs_from_display(self):
        text = "Вот ```code``` и https://example.com"
        r = process_reply(text)
        assert r.decision == Decision.SPEECH_SKIPPED or r.spoken != r.display


class TestMeaningPreservation:
    def test_negation_not_stripped(self):
        r = process_reply("Я не атаковал тролля")
        assert r.spoken is not None
        assert "не" in r.spoken

    def test_quantity_preserved(self):
        r = process_reply("Тролль 5 метров от нас")
        assert r.spoken is not None
        assert "пять" in r.spoken

    def test_condition_preserved(self):
        r = process_reply("Если будет дождь, мы вернёмся")
        assert r.spoken is not None
        assert "Если" in r.spoken

    def test_comparison_preserved(self):
        r = process_reply("Он больше меня, но я быстрее")
        assert r.spoken is not None
        assert "больше" in r.spoken

    def test_quotation_preserved(self):
        r = process_reply('Он сказал: "Не подходи"')
        assert r.spoken is not None
        assert "Не подходи" in r.spoken


class TestBracketMeaningPreservation:
    def test_single_word_bracketed_negation_is_not_removed(self):
        spoken, _ = prepare_speech("Враг [не] здесь.")
        assert spoken is None or "не" in spoken.split()

    def test_full_output_negation_fixture(self):
        r = process_reply("Враг [не] здесь.")
        assert r.decision == Decision.ACCEPTED
        assert r.spoken is not None
        assert "не" in r.spoken.split()

    def test_single_word_bracket_probes_keep_meaning(self):
        spoken, _ = prepare_speech("Скажи [нет].")
        assert spoken is None or "нет" in spoken.split()
        spoken, _ = prepare_speech("Запас [стрелы].")
        assert spoken is None or "стрелы" in spoken.split()

    def test_bracketed_quantity_is_not_discarded(self):
        spoken, _ = prepare_speech("Припасы [две доски] оставим здесь.")
        assert spoken is None or "две доски" in spoken

    def test_bracketed_digit_quantity_kept_and_spoken(self):
        spoken, _ = prepare_speech("Дальность [50 м].")
        assert spoken is not None
        assert "метров" in spoken
        assert "пятьдесят" in spoken

    def test_bracketed_stage_direction_removed(self):
        spoken, _ = prepare_speech("Привет [вздыхает] напарник.")
        assert spoken is not None
        assert "вздыхает" not in spoken
        assert "напарник" in spoken

    def test_paren_stage_direction_still_removed(self):
        spoken, _ = prepare_speech("Привет (вздыхает) напарник.")
        assert spoken is not None
        assert "вздыхает" not in spoken
        assert "напарник" in spoken


class TestProvenanceScope:
    def test_fiction_scope_does_not_cover_a_separate_current_clause(self):
        text = "В рассказе герой отдыхал, а в текущей игре я атаковал тролля."
        assert process_reply(text).decision == Decision.REJECTED_UNVERIFIED_CLAIM

    def test_epistemic_scope_does_not_cover_contrastive_current_clause(self):
        text = "Я думаю о дожде, а тролля я уже атаковал."
        assert process_reply(text).decision == Decision.REJECTED_UNVERIFIED_CLAIM

    def test_bare_hedge_covers_the_assertion_it_introduces(self):
        assert process_reply("Может, я атакую тролля?").decision == Decision.ACCEPTED

    def test_two_sentence_fiction_preface_still_rejected(self):
        text = "В рассказе герой отдыхал. В текущей игре я атаковал тролля."
        assert process_reply(text).decision == Decision.REJECTED_UNVERIFIED_CLAIM

    def test_negative_filler_comma_still_rejected(self):
        text = "Не волнуйся, я атаковал тролля."
        assert process_reply(text).decision == Decision.REJECTED_UNVERIFIED_CLAIM

    def test_benign_introduction_still_accepted(self):
        assert process_reply("Для начала просто поговорим.").decision == (
            Decision.ACCEPTED
        )


class TestSpokenForDisplay:
    def test_matching_accepted_result_is_carried(self):
        raw = "Привет, *вздыхает* напарник."
        result = process_reply(raw, turn_id="t1")
        assert result.spoken == "Привет, напарник."
        assert spoken_for_display(result.display, result) == "Привет, напарник."

    def test_matching_rejected_result_skips_speech(self):
        result = process_reply("Я атаковал тролля", turn_id="t1")
        assert result.spoken is None
        assert spoken_for_display(result.display, result) is None

    def test_matching_skipped_result_skips_speech(self):
        result = process_reply("```only code```", turn_id="t1")
        assert result.decision == Decision.SPEECH_SKIPPED
        assert spoken_for_display(result.display, result) is None

    def test_previous_accepted_outcome_is_not_reused(self):
        accepted = process_reply("Обычный ответ.", turn_id="t1")
        rejected = process_reply("Я атаковал тролля", turn_id="t2")
        # A rejected turn must never expose the previous accepted outcome.
        assert spoken_for_display(rejected.display, rejected) is None
        assert spoken_for_display("другой ответ", accepted) != accepted.spoken

    def test_plain_string_uses_shared_pipeline(self):
        assert spoken_for_display("Привет, *вздыхает* напарник.") == "Привет, напарник."
        assert spoken_for_display("Я атаковал тролля") is None

    def test_speech_result_answer_used_directly(self):
        result = process_reply("Привет, *вздыхает* напарник.")
        assert spoken_for_display(result) == result.spoken


class TestKnownSecretBoundary:
    KEY = "sk-proj-" + "-".join(["REVIEWONLYA1"] * 4)

    def test_known_secret_rejected_as_sensitive(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", self.KEY)
        r = process_reply(self.KEY)
        assert r.decision == Decision.REJECTED_SENSITIVE
        assert self.KEY not in r.display
        assert r.spoken is None

    def test_known_secret_withheld_from_spoken_outcomes(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", self.KEY)
        # Normal branch.
        assert spoken_for_display(self.KEY) is None
        # Precomputed and cached-result branches.
        leaky = SpeechResult(
            decision=Decision.ACCEPTED, display=self.KEY, spoken=self.KEY
        )
        assert spoken_for_display(leaky) is None
        assert spoken_for_display(self.KEY, leaky) is None

    def test_known_secret_hidden_in_sentence_withheld(self, monkeypatch):
        monkeypatch.setenv("MARTINBRIDGE_TOKEN", self.KEY)
        r = process_reply("Значение: " + self.KEY + " — конец.")
        assert r.decision == Decision.REJECTED_SENSITIVE
        assert self.KEY not in r.display

    def test_ordinary_text_unaffected_without_known_secret(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("MARTINBRIDGE_TOKEN", raising=False)
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        r = process_reply("Привет, как дела?")
        assert r.decision == Decision.ACCEPTED
        assert spoken_for_display(r.display, r) == r.spoken
