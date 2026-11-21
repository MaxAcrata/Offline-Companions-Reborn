"""Deterministic text recognition and the CLI path through the existing HTTP client."""

import json
import uuid
from unittest.mock import Mock

import pytest

from martin_ai.cli import main
from martin_ai.errors import MartinAIError
from martin_ai.text_commands import parse_text_command

PHRASES = ["Мартин, за мной", "Мартин, дерево", "Мартин, ремонт"]

COMMAND_PHRASES = [
    ("Мартин, за мной", "follow_player"),
    ("Мартин, дерево", "gather_wood"),
    ("Мартин, камень", "gather_stone"),
    ("Мартин, ремонт", "repair_restock"),
]


@pytest.mark.parametrize("phrase,command", COMMAND_PHRASES)
def test_four_commands_phrase_map(phrase, command):
    assert parse_text_command(phrase) == command


@pytest.mark.parametrize("phrase", PHRASES)
def test_supported_phrases(phrase):
    assert parse_text_command(phrase) in {
        "follow_player",
        "gather_wood",
        "gather_stone",
        "repair_restock",
    }


@pytest.mark.parametrize(
    "phrase",
    [
        "мартин за мной",
        "МАРТИН, ЗА МНОЙ!",
        "мАрТиН, зА мНоЙ?",
        "  Мартин,   за   мной   ",
        "\tМартин,\nза\tмной\t",
        "Мартин,\u00a0за\u00a0мной",
        "Мартин... за мной!!!",
        "«Мартин, за мной!»",
        "„Мартин: за мной…“",
        "“Мартин; за мной?”",
        "[Мартин] (за мной).",
        "{Мартин} — за - мной!",
        "'Мартин, за мной'",
        "‘Мартин, за мной’",
        '"Мартин, за мной"',
        "Мартин,за мной",
        "мартин дерево",
        "МАРТИН, ДЕРЕВО!",
        "Мартин... дерево!!!",
        "«Мартин, камень!»",
        "Мартин,ремонт",
    ],
)
def test_normalized_variants(phrase):
    assert parse_text_command(phrase) in {
        "follow_player",
        "gather_wood",
        "gather_stone",
        "repair_restock",
    }


@pytest.mark.parametrize(
    "phrase",
    [
        "",
        "   ",
        "!?,…",
        "Мартин",
        "за мной",
        "следуй за мной",
        "иди за мной",
        "Мартин, стой",
        "Мартин, атакуй",
        "Мартин, не иди за мной",
        "Мартин, за мной пожалуйста",
        "пожалуйста Мартин за мной",
        "Мартин, за мною",
        "Мартин, иди ко мне",
        "Марти, за мной",
        "Мар-тин, за мной",
        "Мартин, замной",
        "Мартин, с ледуй за мной",
        "Мартин/за/мной",
        "Мартин_за_мной",
        "Мартин, за мной 123",
        "Мартин, за мной; Мартин, стой",
        "Мартин, за мной Мартин, за мной",
        "Martin, follow me",
        "Mартин, за мной",
        "Мартин, за мнoй",
        "Мартин, за\u200b мной",
        None,
        42,
        ["Мартин, за мной"],
    ],
)
def test_unknown_phrases_are_rejected_exactly(phrase):
    with pytest.raises(MartinAIError) as caught:
        parse_text_command(phrase)
    assert caught.value.code == "unknown_text_command"


@pytest.mark.parametrize("phrase", ["Мартин, стой", "", "Мартин, за мной пожалуйста"])
def test_unknown_text_does_not_construct_client(monkeypatch, capsys, phrase):
    # Even without a token, the rejection is the text error, before any client I/O.
    monkeypatch.delenv("MARTINBRIDGE_TOKEN", raising=False)
    factory = Mock()
    monkeypatch.setattr("martin_ai.cli.BridgeClient", factory)
    assert main(["text", phrase]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert json.loads(output.err)["error"]["code"] == "unknown_text_command"
    factory.assert_not_called()


def test_unknown_input_and_token_are_not_echoed(token, monkeypatch, capsys, wire):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    assert main(["text", token]) == 1
    output = capsys.readouterr()
    assert token not in output.out + output.err
    assert not wire.connections


def final_record(record, status="completed"):
    return record | {
        "status": status,
        "invocation": "called",
        "observation": {
            "current": "indeterminate",
            "highest": "approach_observed",
            "reason": "uniqueness_not_fresh",
        },
        "terminal": {
            "verdict": "not_confirmed" if status == "completed" else status,
            "reason": "observation_window_expired"
            if status == "completed"
            else "superseded",
        },
    }


@pytest.mark.parametrize("phrase", PHRASES)
def test_text_uses_existing_http_client_and_preserves_result(
    token,
    monkeypatch,
    capsys,
    wire,
    health,
    record,
    phrase,
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    final = final_record(record)
    wire.add(health)
    wire.add(health)
    wire.add(record, status=202)
    wire.add(final)
    assert main(["text", phrase]) == 0
    output = capsys.readouterr()
    assert json.loads(output.out) == final
    assert token not in output.out + output.err
    posts = wire.requests("POST")
    assert len(posts) == 1 and posts[0].args == ("POST", "/v1/commands")
    body = json.loads(posts[0].kwargs["body"])
    assert set(body) == {"command", "client_request_id"}
    expected_command = {
        "Мартин, за мной": "follow_player",
        "Мартин, дерево": "gather_wood",
        "Мартин, ремонт": "repair_restock",
    }[phrase]
    assert body["command"] == expected_command
    assert uuid.UUID(body["client_request_id"]).version == 4
    assert posts[0].kwargs["headers"]["Authorization"] == "Bearer " + token
    assert wire.requests("GET")[-1].args == (
        "GET",
        "/v1/commands/" + record["command_id"],
    )
    assert len(wire.requests("GET")) == 3


@pytest.mark.parametrize(
    "phrase,command",
    [
        ("Мартин, дерево", "gather_wood"),
        ("Мартин, камень", "gather_stone"),
        ("Мартин, ремонт", "repair_restock"),
    ],
)
def test_work_mode_phrase_posts_command_name(
    token, monkeypatch, capsys, wire, health, record, phrase, command
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    final = final_record(record) | {"command": command}
    wire.add(health)
    wire.add(health)
    wire.add(record | {"command": command}, status=202)
    wire.add(final)
    assert main(["text", phrase, "--no-wait"]) == 0
    posts = wire.requests("POST")
    assert len(posts) == 1
    body = json.loads(posts[0].kwargs["body"])
    assert body["command"] == command


@pytest.mark.parametrize(
    "subcommand,command",
    [
        ("wood", "gather_wood"),
        ("stone", "gather_stone"),
        ("repair", "repair_restock"),
        ("follow", "follow_player"),
    ],
)
def test_direct_subcommands_post_command_name(
    token, monkeypatch, capsys, wire, health, record, subcommand, command
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add(health)
    wire.add(health)
    wire.add(record | {"command": command}, status=202)
    assert main([subcommand, "--no-wait"]) == 0
    posts = wire.requests("POST")
    assert len(posts) == 1
    body = json.loads(posts[0].kwargs["body"])
    assert body["command"] == command


def test_text_no_wait_returns_exact_acceptance(
    token, monkeypatch, capsys, wire, health, record
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add(health)
    wire.add(health)
    wire.add(record, status=202)
    assert main(["text", PHRASES[0], "--no-wait"]) == 0
    assert json.loads(capsys.readouterr().out) == record
    assert len(wire.requests()) == 3


@pytest.mark.parametrize("status", ["refused", "aborted"])
def test_text_refusal_preserves_terminal_and_exit_code(
    token, monkeypatch, capsys, wire, health, record, status
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add(health)
    wire.add(health)
    wire.add(record, status=202)
    final = final_record(record, status)
    wire.add(final)
    assert main(["text", PHRASES[1]]) == 3
    assert json.loads(capsys.readouterr().out) == final


@pytest.mark.parametrize(
    "error_type,code",
    [(ConnectionRefusedError, "server_unavailable"), (TimeoutError, "timeout")],
)
def test_text_connection_errors_safe(
    token, monkeypatch, capsys, wire, error_type, code
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.fail(error_type(token))
    assert main(["text", PHRASES[2]]) == 1
    output = capsys.readouterr()
    assert output.out == "" and token not in output.err
    assert json.loads(output.err)["error"]["code"] == code
    assert not wire.requests("POST")


def test_text_pre_send_failure_retries(
    token, monkeypatch, capsys, wire, health, record
):
    # Pre-send failure (connect): nothing left the client — the CLI path retries
    # once and succeeds; only the successful attempt reaches request() (S2.8).
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add(health)
    wire.add(health)
    wire.fail(ConnectionRefusedError(), phase="connect")
    wire.add(health)
    wire.add(record, status=202)
    assert main(["text", PHRASES[0], "--no-wait"]) == 0
    assert json.loads(capsys.readouterr().out) == record
    posts = wire.requests("POST")
    assert len(posts) == 1
    body = json.loads(posts[0].kwargs["body"])
    assert uuid.UUID(body["client_request_id"]).version == 4


def test_text_missing_session_no_post(token, monkeypatch, capsys, wire, health):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add(health | {"game_session": "none", "world_uid": None})
    assert main(["text", PHRASES[0]]) == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "no_game_session"
    assert not wire.requests("POST")


def test_text_http_auth_failure_safe(token, monkeypatch, capsys, wire):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add({}, status=401, raw=token.encode())
    assert main(["text", PHRASES[0]]) == 1
    output = capsys.readouterr()
    assert token not in output.err and output.out == ""
    assert json.loads(output.err)["error"]["code"] == "unauthorized"
    assert not wire.requests("POST")


def test_text_history_missing_does_not_resend(
    token, monkeypatch, capsys, wire, health, record
):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    wire.add(health)
    wire.add(health)
    wire.add(record, status=202)
    wire.add({}, status=404)
    assert main(["text", PHRASES[0]]) == 1
    error = json.loads(capsys.readouterr().err)["error"]
    assert (
        error["code"] == "history_unavailable"
        and error["command_id"] == record["command_id"]
    )
    assert len(wire.requests("POST")) == 1


@pytest.mark.parametrize("wait", ["0", "31", "nan", "inf"])
def test_text_invalid_wait_no_http(token, monkeypatch, capsys, wire, wait):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    assert main(["text", PHRASES[0], "--wait-seconds", wait]) == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_wait"
    assert not wire.connections


def test_text_requires_phrase_before_client(monkeypatch):
    factory = Mock()
    monkeypatch.setattr("martin_ai.cli.BridgeClient", factory)
    with pytest.raises(SystemExit) as caught:
        main(["text"])
    assert caught.value.code == 2
    factory.assert_not_called()
