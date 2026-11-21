"""Finite local speech styles: plain neutral text or escaped, bounded SSML."""

import re
from html import escape

PROFILES = {
    "neutral": "Нейтральный",
    "friendly": "Дружелюбный",
    "concerned": "Настороженный",
    "storytelling": "Рассказчик",
}
# Silero supports named pitch/rate values; avoid extreme transformations.
PARAMETERS = {
    "friendly": ("medium", "medium", 180),
    "concerned": ("fast", "medium", 100),
    "storytelling": ("slow", "low", 280),
}
SAMPLE_TEXT = (
    "Привет, путник! Я рядом. Расскажи, как прошло твоё путешествие? "
    "У лесного озера можно спокойно отдохнуть."
)


def synthesis_request(text, profile):
    if not isinstance(profile, str) or profile not in PROFILES:
        raise ValueError("invalid_speech_profile")
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise ValueError("invalid_speech_text")
    if profile == "neutral":
        return {"text": text}
    rate, pitch, pause = PARAMETERS[profile]
    # At most 32 parts, without discarding any of the original text.
    parts = re.split(r"(?<=[.!?…])\s+", text, maxsplit=31)
    body = f'<break time="{pause}ms"/>'.join(escape(part) for part in parts)
    ssml = f'<speak><prosody rate="{rate}" pitch="{pitch}">{body}</prosody></speak>'
    return {"ssml_text": ssml}
