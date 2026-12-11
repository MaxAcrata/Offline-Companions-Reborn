# Local model facts verified by Codex

This input supersedes any instruction to inspect external directories during the MiMo run. Keep the requested external paths as read-only runtime settings. Do not query or scan those paths in this agent invocation. Implement and test in this worktree using synthetic fixtures or a mocked loader. The reviewer will separately check host access and actual offline inference where feasible.

Adapter directory: D:\Projects\Martin-Model-Training\outputs\bf16-lora-correction-01\20261206-180502-da98444f\adapter. It contains adapter_config.json and adapter_model.safetensors (24,804,160 bytes). Fields: peft_type=LORA, task_type=CAUSAL_LM, base_model_name_or_path=Qwen/Qwen3.5-4B, inference_mode=true, r=8, lora_alpha=16. Candidate local base directory exists at D:\Projects\Martin-Model-Training\models\Qwen3.5-4B-BF16. Engine must check base/model/adapter files and the actual runtime on explicit Apply, and preserve the previous engine on actionable startup failure. Base and adapted runtime were not smoke-tested in this preparation. No external weights are staged here. Do not auto-download dependencies or models.

Start implementation with the KTO GUI and log integration using only this worktree. Record any runtime item you could not verify in the handoff, rather than holding all GUI work for external access.
