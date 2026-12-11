# Codex audit — MARTIN-CONTEXT-GROUNDING-01

Audit date: 2026-11-28 (Europe/Vilnius). Changes requested for 2026-11-27.
Worktree: D:/Projects/MARTIN-CONTEXT-GROUNDING-01
Branch: codex/martin-context-grounding-01
Reviewed HEAD: 6afad41; committed range: 8e4572c..6afad41, plus current working changes.
Verdict: NOT READY.

## Scope and identity

Read-only source audit by Codex at the user's explicit request. No independent second agent was dispatched. Existing .ai-workflow STATE/TASK/HANDOFF describe MARTIN-PERSONA-A14-INTEGRATION in a different worktree, with Codex developer and MiMo reviewer. They do not identify or approve this snapshot. No role/stage transition or existing review report was changed; this is a separate audit, not sign-off of that integration.

Working changes present before the audit: MartinAI/martin_ai/{chasm_dialogue,chasm_reflection,chasm_text,factual_queries,persona_speech}.py; untracked MartinAI/tests/test_context_grounding.py, probe_contour.py, results/. Source, dependencies, game installation and models were not modified. No commit/push/deployment.

## Findings

### F1 — HIGH / P1: activity evidence permits completed combat actions

Location: MartinAI/martin_ai/persona_speech.py:392-394 (committed change).

The evidence exemption applies to every _ACTION_CLAIM_STEMS verb when any topic matches. in_combat=True therefore corroborates kills and equipment changes even though the bridge reports neither result. _COMPLETION_CLAIM_STEMS, added in the working changes, covers gathering/crafting but omits убил, сразил, взял and other existing action verbs.

Reproduced using process_reply with facts health=40, max_health=100, telemetry.combat.in_combat=True and evidence_from_facts(facts): both “Я убил врага.” and “Я взял меч.” return accepted with nonempty spoken text. Previously they were rejected without evidence. This defeats the grounding boundary and can speak false action completion.

Fix: allow only explicitly corroborated ongoing actions; retain unconditional rejection of unverified completed outcomes/equipment changes. Add negative tests with combat evidence, rather than treating all combat-topic verbs as proven.

### F2 — HIGH / P1: queued reactions lose session identity and freshness fences

Locations: MartinAI/martin_live/event_reactions.py:382-388; MartinAI/martin_ai/unified_gui.py:624-645; MartinAI/martin_ai/chasm_dialogue.py:241-252 (committed changes).

ReactionEvent contains world_uid/session_epoch/companion_id, but ReactionEngine strips them from the outgoing request. GUI forwarding also discards event_id and observed_at_utc. The memory child receives only type/details/digest. Current-snapshot pre/post checks prove the session of generation, not the origin of the event being described. A delayed event can therefore be interpreted as confirmed evidence after rebinding or reconnecting the memory child, while the same audio worker generation remains alive. There is also no admission-side PTT generation check for an event already queued before recording_started.

Reproduced headlessly: Panel.handle(('audio',1), 'voice', old_health_drop) forwards /react while Panel.binding is a different world/epoch/companion and the event timestamp is from the previous day. No rejection occurs. ReactionEngine request inspection confirms origin identity is absent even before forwarding.

Fix: preserve event identity, timestamp, event ID and capture generation end to end; compare with current GUI binding and current memory snapshot, enforce an event age bound and reject requests invalidated by new PTT/reconnect. Add queued-old-event integration tests.

### F3 — MEDIUM / P2: current-health validation accepts maximum or ignores other numbers

Location: MartinAI/martin_ai/persona_speech.py:414-420 (uncommitted change).

_state_corroborated accepts the first number if it matches either health or max_health. With health=40 and max_health=100, “У меня 100 здоровья.” is accepted and spoken. “У меня 40 здоровья из 999.” is also accepted: only the first number is checked. A maximum is not current health, and matching one field cannot validate a whole numeric assertion.

Fix: bind each stated numeric value to its semantic field and validate all asserted values, units and percentages; refuse ambiguous combinations. Add tests for health != max_health and incorrect second numbers.

### F4 — MEDIUM / P2: a hedge or trailing question exempts independent player claims

Location: MartinAI/martin_ai/persona_speech.py:178-185 (uncommitted change).

The new player-state guard skips an entire sentence if any uncertainty marker appears anywhere in it, or if it ends in a question mark. That exempts independent assertions. Reproduced with process_reply: “Не знаю, где враг, но ты ранен.” and “Ты ранен, нужна помощь?” both return accepted with spoken text. The first hedge is about enemy location; the second sentence asserts injury before asking about help.

Fix: scope uncertainty and questions to the particular player-state clause, preserving rejection for independent assertions. Add these mixed-clause regression cases alongside the existing simple questions.

### F5 — MEDIUM / P2: local commands and errors leave reactions permanently busy

Locations: MartinAI/martin_ai/unified_gui.py:515-517,551-552 (committed change).

Every successful send sets pending_turn=True, including local commands. Only an answer clears it. /speech off, /facts and other local commands return notices/speech_enabled/prompt without an answer; errors and reconnect also do not reset this flag. All later game_event requests are silently dropped until some subsequent conversational answer happens to clear it.

Reproduced headlessly: after successful send('/speech off') followed by a memory prompt event, pending_turn remains True. The new game_event gate then blocks reactions despite the memory loop being ready.

Fix: track only an actual pending generation or clear the matching busy flag on terminal prompt/error/stopped/reconnect paths. Add command/error/reconnect-to-reaction integration tests.

### F6 — MEDIUM / P2: combat target presence is treated as visual perception

Location: MartinAI/martin_ai/persona_speech.py:422-428 (uncommitted change).

The new state corroboration accepts “вижу” based on in_combat/has_target plus topic words, although those fields do not establish line of sight or the claimed location. Reproduced with in_combat=True, has_target=True: “Я вижу врага за горой.” returns accepted and is spoken. The sentence-wide combat keyword exemption can likewise allow unrelated visual claims in other clauses of the same sentence.

Fix: only allow the exact target/combat facts supplied by telemetry; do not grant visual/location claims without corresponding authoritative fields. Scope corroboration to the specific claim rather than a topic word elsewhere in the sentence.

## Checks actually run

Python: C:/Users/Admin/AppData/Local/Programs/Python/Python312/python.exe. No dependencies installed.
Working directory: D:/Projects/MARTIN-CONTEXT-GROUNDING-01/MartinAI.

- python.exe -m pytest -q -p no:cacheprovider: exit 0, 1801 passed in 49.38s.
- python.exe -m ruff check martin_ai martin_live tests: exit 1, 22 errors.
- python.exe -m ruff format --check martin_ai martin_live tests: exit 1, 7 files would be reformatted, 112 already formatted.
- python.exe -m bandit -r martin_ai martin_live -q: exit 0, no findings.
- Additional stdin Python probes: actual process_reply calls and headless Panel methods, using mocks for transport. They reproduce F1-F6 without network, game actions, models or audio.

Formatting failures affect chasm_dialogue.py, chasm_memory_a4.py, persona_speech.py, martin_live/event_reactions.py and three changed/new test files. These required project checks remain failing despite green pytest.

## Limits

No live game, microphone recording, audible playback, model generation or paid API request was exercised by the auditor. Existing probe_contour results were not treated as fresh acceptance evidence. Passing unit tests do not cover the demonstrated semantic and interprocess failures. The audit covers the current dirty snapshot, not a claim that commit 6afad41 alone includes the uncommitted fixes.
