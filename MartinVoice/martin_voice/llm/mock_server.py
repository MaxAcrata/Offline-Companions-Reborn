"""Встроенный локальный мок OpenAI-совместимого LLM для проверки цепочки ответа.

Запуск через `--mock-llm`: поднимается на 127.0.0.1 (случайный порт) внутри
процесса приложения — никаких внешних процессов и ключей.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

log = logging.getLogger(__name__)

MOCK_REPLY = (
    "Это тестовый ответ локального мока LLM. "
    "Цепочка работает: распознавание, ответ и озвучка выполнены."
)


class _MockHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/v1/chat/completions":
            self.send_error(404, "not found")
            return
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            body = {}
        _ = body  # модель/сообщения не проверяем — мок отвечает всегда
        payload = json.dumps({"choices": [{"message": {"content": MOCK_REPLY}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args) -> None:  # тихо — не засорять консоль
        pass


def start_mock_llm() -> tuple[HTTPServer, str]:
    """Поднимает мок-сервер на 127.0.0.1:0. Returns (server, base_url)."""
    server = HTTPServer(("127.0.0.1", 0), _MockHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, name="mock-llm", daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    log.info("Mock LLM поднят: %s/v1/chat/completions", base_url)
    return server, base_url


def stop_mock_llm(server: HTTPServer | None) -> None:
    if server is not None:
        server.shutdown()
        server.server_close()
