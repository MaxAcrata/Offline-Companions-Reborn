"""Safe public errors: never include tokens, response bodies or OS exceptions."""


class MartinAIError(Exception):
    def __init__(
        self, code: str, message: str, *, http_status: int | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status


class ConfigurationError(MartinAIError):
    def __init__(self) -> None:
        super().__init__(
            "invalid_configuration",
            "Use a 64-hex MARTINBRIDGE_TOKEN, port 1024..65535 and timeout 0.1..10s.",
        )


class AuthenticationError(MartinAIError):
    def __init__(self, status: int = 401) -> None:
        super().__init__("unauthorized", "Bearer token rejected.", http_status=status)


class ServerUnavailable(MartinAIError):
    def __init__(self, *, ambiguous: bool = False) -> None:
        super().__init__("server_unavailable", "Local MartinBridge is unavailable.")
        # True when the connection was already up: the request may have reached
        # the bridge and its outcome is unknown (Codex audit F1).
        self.ambiguous = ambiguous


class RequestTimeout(MartinAIError):
    def __init__(self) -> None:
        super().__init__(
            "timeout", "MartinBridge request timed out; outcome may be unknown."
        )


class ProtocolError(MartinAIError):
    def __init__(self) -> None:
        super().__init__(
            "invalid_response", "Invalid or incompatible Stage A response."
        )


class CommandNotFound(MartinAIError):
    def __init__(self) -> None:
        super().__init__(
            "history_unavailable",
            "Command is unknown, expired (60s after completion) "
            "or evicted (128 records). "
            "Its outcome is unknown; do not resubmit it.",
            http_status=404,
        )


class HttpError(MartinAIError):
    def __init__(self, status: int, code: str = "http_error") -> None:
        super().__init__(code, f"MartinBridge HTTP error {status}.", http_status=status)
