"""Offline dry-run CLI (A12 I1): ``python -m martin_integration.dry_run``.

Reads JSON Lines frames on stdin and writes exactly one structured JSON line
per input line on stdout. EOF terminates cleanly (exit 0). Malformed, oversized
or contract-violating frames are answered with a single safe ``rejected``
result - the stream never crashes and never echoes the input text.

This CLI is data-only. It performs NO Bridge/LLM/audio/network call and cannot
dispatch a game command (``dry_run`` is forced true, ``executed`` is always
false). A fixture field ``origin: "stt"`` does NOT prove real STT origin.

Seam to the real worker (post-acceptance, NOT part of this stage): a future
adapter maps real STT events and coordinator state into the very same
``utterance`` / ``session_state`` frames consumed here, without loading any
model in this process.
"""

from __future__ import annotations

import sys
from typing import BinaryIO, TextIO

from martin_integration import catalog, protocol
from martin_integration.router import Router

# Read cap per line: frame limit + newline + one byte to detect truncation.
_READ_CAP = protocol.MAX_FRAME_BYTES + 2


def _read_bounded_line(buffer: BinaryIO) -> tuple[bytes | None, bool]:
    """Read one line with a hard byte cap.

    Returns ``(bytes, truncated)``. ``truncated`` is True when the line exceeded
    the read cap and its tail was drained and discarded. Returns ``(None, False)``
    on EOF.
    """
    line = buffer.readline(_READ_CAP)
    if not line:
        return None, False
    if line.endswith(b"\n") or len(line) < _READ_CAP:
        # Complete line, or a final line without a trailing newline (EOF).
        return line, False
    # Hit the cap without a newline: the frame is oversized. Drain the rest of
    # the line so the stream stays aligned, then report the truncation.
    while True:
        chunk = buffer.readline(_READ_CAP)
        if not chunk or chunk.endswith(b"\n"):
            break
    return line, True


def process_stream(buffer: BinaryIO, out: TextIO) -> int:
    """Run the JSON Lines loop; returns 0 on EOF. No downstream calls."""
    router = Router()
    while True:
        raw, truncated = _read_bounded_line(buffer)
        if raw is None:
            out.flush()
            return 0
        if truncated:
            payload = protocol.route_result(
                utterance_id=None,
                route="rejected",
                intent=None,
                reason=protocol.REASON_OVERSIZE_FRAME,
                generation=router.generation,
                session=router.session,
                catalog_version=catalog.CATALOG_VERSION,
            )
        else:
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError:
                payload = protocol.route_result(
                    utterance_id=None,
                    route="rejected",
                    intent=None,
                    reason=protocol.REASON_INVALID_ENCODING,
                    generation=router.generation,
                    session=router.session,
                    catalog_version=catalog.CATALOG_VERSION,
                )
            else:
                payload = router.handle_line(line)
        out.write(protocol.to_json_line(payload) + "\n")
        out.flush()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. ``argv`` is accepted and ignored (no options in v1)."""
    del argv
    # The contract is UTF-8 JSON Lines regardless of the console code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):  # pragma: no cover - exotic streams
                pass
    stdin_buffer: BinaryIO = getattr(sys.stdin, "buffer", sys.stdin)
    return process_stream(stdin_buffer, sys.stdout)


if __name__ == "__main__":
    raise SystemExit(main())
