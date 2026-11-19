# A12 manual protocol

Developer MiMo: verify task/branch/root before changes. Edit only allowed paths; run required checks. Write A12_MIMO_HANDOFF_RU.md, hashes and .ai-workflow/HANDOFF.md; set stage=awaiting_review, then stop writing code.

Reviewer Codex: only after awaiting_review, verify actual diff/hashes; stale files => STALE. Do not edit source while reviewing. Write a distinct A12_CODEX_AUDIT_RU.md with evidence and READY/NOT READY/INCOMPLETE/STALE; update reviewer-managed review_cycle and state. Max 3 cycles; escalate remaining blockers without silently resetting counters.

Human controls task handoff. No auto commit/push/merge/deploy. Other worktrees and historical runtime reviews are not part of this task. Offline dry-run readiness is not full A12 or gameplay acceptance.
