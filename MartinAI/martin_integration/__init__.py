"""Neutral integration package for the A12 offline dry-run (I0/I1).

Stdlib only. No game, audio, STT/TTS, LLM, Bridge or network code lives here and
no real downstream call is performed anywhere in this package. This module is
intentionally NOT named ``martin_ai`` and never imports it: two different
``martin_ai`` packages must never be loaded into one interpreter (see
``MartinAI/chasm/A12_CONTRACT_RU.md``).

Scope of this version: catalog metadata, the JSON Lines contract, deterministic
routing classification/resolution and an offline dry-run CLI. Execution is a
documented no-op seam (always ``dry_run=true``, ``executed=false``).
"""

__all__ = ["__version__"]

__version__ = "0.1.0-a12-i1"
