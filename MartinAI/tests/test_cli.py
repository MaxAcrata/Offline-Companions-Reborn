import json
from unittest.mock import Mock

import pytest

from martin_ai.cli import main
from martin_ai.errors import AuthenticationError, CommandNotFound


@pytest.fixture
def fake(monkeypatch, token):
    monkeypatch.setenv("MARTINBRIDGE_TOKEN", token)
    client = Mock()
    factory = Mock(return_value=client)
    monkeypatch.setattr("martin_ai.cli.BridgeClient", factory)
    return factory, client


@pytest.mark.parametrize("command", ["health", "state"])
def test_read_commands(fake, capsys, health, command):
    factory, client = fake
    getattr(client, command).return_value = health
    assert main(["--port", "9001", "--timeout", "1", command]) == 0
    assert json.loads(capsys.readouterr().out) == health
    assert factory.call_args.kwargs == {"port": 9001, "timeout": 1.0}


def test_follow_waits_without_claiming_execution(fake, capsys, record):
    _, client = fake
    client.command.return_value = record
    final = record | {"status": "completed", "terminal": {"verdict": "not_confirmed"}}
    client.wait_for_command.return_value = final
    assert main(["follow"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["execution_verified"] is False and "success" not in result
    client.wait_for_command.assert_called_once_with(record["command_id"], timeout=15.0)


def test_follow_no_wait(fake, capsys, record):
    _, client = fake
    client.command.return_value = record
    assert main(["follow", "--no-wait"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "queued"
    client.wait_for_command.assert_not_called()


@pytest.mark.parametrize("status", ["refused", "aborted"])
def test_refusal_exit_code(fake, capsys, record, status):
    _, client = fake
    client.command.return_value = record | {"status": status}
    assert main(["follow"]) == 3
    assert json.loads(capsys.readouterr().out)["status"] == status
    client.wait_for_command.assert_not_called()


@pytest.mark.parametrize("wait", ["0", "31", "nan", "inf"])
def test_invalid_wait_never_sends(fake, capsys, wait):
    _, client = fake
    assert main(["follow", "--wait-seconds", wait]) == 1
    client.command.assert_not_called()
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_wait"


def test_cli_safe_auth_error(fake, token, capsys):
    _, client = fake
    client.health.side_effect = AuthenticationError()
    assert main(["health"]) == 1
    output = capsys.readouterr()
    assert output.out == "" and token not in output.err
    assert json.loads(output.err)["error"]["code"] == "unauthorized"


def test_cli_history_missing_never_creates_second_intention(fake, capsys, record):
    _, client = fake
    client.command.return_value = record
    client.wait_for_command.side_effect = CommandNotFound()
    assert main(["follow"]) == 1
    error = json.loads(capsys.readouterr().err)["error"]
    assert error["code"] == "history_unavailable"
    assert error["command_id"] == record["command_id"]
    client.command.assert_called_once()


def test_missing_environment_token(monkeypatch, capsys):
    monkeypatch.delenv("MARTINBRIDGE_TOKEN", raising=False)
    assert main(["health"]) == 1
    assert (
        json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_configuration"
    )


def test_interrupt_reports_no_cancel(fake, capsys):
    _, client = fake
    client.health.side_effect = KeyboardInterrupt()
    assert main(["health"]) == 130
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "interrupted"
