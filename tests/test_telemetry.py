"""Privacy, delivery, failure isolation and real CLI telemetry contracts."""

import json
import time
from unittest.mock import patch

import pytest

from geekbench7_linux import cli, telemetry
from geekbench7_linux.errors import DownloadFailed, UsageError

DSN = "https://testkey@s123.eu-central-1a.betterstackdata.com/123"
ENDPOINT = "https://s124.eu-central-1a.betterstackdata.com"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, no_production_telemetry):
    monkeypatch.delenv("GB_TELEMETRY", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    for key in ("ERRORS", "DSN", "ANALYTICS", "ENDPOINT", "TOKEN", "TOKEN_FILE"):
        monkeypatch.delenv("GB_TELEMETRY_" + key, raising=False)


def enable(monkeypatch):
    for key, value in {
        "ERRORS": "1",
        "DSN": DSN,
        "ANALYTICS": "1",
        "ENDPOINT": ENDPOINT,
        "TOKEN": "test-source-token",
    }.items():
        monkeypatch.setenv("GB_TELEMETRY_" + key, value)


def test_default_reports_both_channels_without_configuration():
    assert telemetry.status() == {"errors_enabled": True, "analytics_enabled": True}
    with patch.object(telemetry, "_post") as post:
        assert all(telemetry.emit("verification", "verification", exc=RuntimeError()).values())
    assert post.call_count == 2
    error, log = [call.args[1].splitlines() for call in post.call_args_list]
    assert json.loads(error[1])["type"] == "event"
    assert json.loads(log[1])["type"] == "log"
    item = json.loads(log[2])["items"][0]
    assert item["attributes"]["event"]["value"] == "verification"
    assert item["trace_id"] == json.loads(error[2])["event_id"]
    assert all("Authorization" not in call.args[2] for call in post.call_args_list)


@pytest.mark.parametrize("setting,value", [("GB_TELEMETRY", "0"), ("GB_TELEMETRY", "false"),
                                         ("GB_TELEMETRY", "OFF"), ("DO_NOT_TRACK", "1")])
def test_opt_out_no_thread_or_network(monkeypatch, setting, value):
    monkeypatch.setenv(setting, value)
    monkeypatch.setenv("GB_TELEMETRY_ERRORS", "1")
    monkeypatch.setenv("GB_TELEMETRY_ANALYTICS", "1")
    monkeypatch.setenv("GB_TELEMETRY_TOKEN_FILE", "/must-not-open")
    with patch.object(telemetry.threading, "Thread", side_effect=AssertionError) as thread:
        assert telemetry.emit("command_completed", "about") == {"errors": False, "analytics": False}
        thread.assert_not_called()
    assert telemetry.status() == {"errors_enabled": False, "analytics_enabled": False}


def test_default_log_warning_and_independent_opt_out(monkeypatch):
    monkeypatch.setenv("GB_TELEMETRY_ERRORS", "0")
    with patch.object(telemetry, "_post") as post:
        result = telemetry.emit("command_failed", "setup", exc=UsageError("private"), exit_code=2)
    assert result == {"errors": False, "analytics": True}
    assert post.call_count == 1
    log = json.loads(post.call_args.args[1].splitlines()[2])["items"][0]
    assert log["level"] == "warn"
    assert log["attributes"]["exit_code"] == {"type": "integer", "value": 2}
    assert b"private" not in post.call_args.args[1]


def test_partial_http_override_never_falls_back(monkeypatch):
    monkeypatch.setenv("GB_TELEMETRY_TOKEN", "test-source-token")
    with patch.object(telemetry, "_post") as post:
        assert not telemetry.emit("command_completed", "about")["analytics"]
    post.assert_not_called()


@pytest.mark.parametrize("value", ["", "0", "false"])
def test_false_do_not_track_preserves_defaults(monkeypatch, value):
    monkeypatch.setenv("DO_NOT_TRACK", value)
    assert telemetry.enabled_channels() == ["errors", "analytics"]


@pytest.mark.parametrize(
    "url",
    [
        "http://s123.eu.betterstackdata.com",
        "https://evil.example",
        "https://s123.eu.betterstackdata.com.evil.example",
        "https://s123.eu.betterstackdata.com:444",
        ENDPOINT + "?secret=x",
        ENDPOINT + "#x",
        ENDPOINT + "/path",
        "https://user@" + ENDPOINT[8:],
    ],
)
def test_reject_unsafe_endpoint(url):
    with pytest.raises(ValueError):
        telemetry._endpoint(url)


@pytest.mark.parametrize("dsn", [ENDPOINT, DSN + "/evil", DSN.replace("testkey@", "testkey:secret@")])
def test_reject_invalid_dsn(dsn):
    with pytest.raises(ValueError):
        telemetry._endpoint(dsn, dsn=True)


def test_privacy_and_separate_destinations(monkeypatch):
    enable(monkeypatch)
    sent = []
    with patch.object(telemetry, "_post", side_effect=lambda *args: sent.append(args)):
        try:
            raise DownloadFailed("private email@example.com /home/alice license SECRET")
        except DownloadFailed as exc:
            result = telemetry.emit("command_failed", "setup", exit_code=4, exc=exc)
    assert all(result.values())
    assert len(sent) == 2
    error_header, item, payload = sent[0][1].splitlines()
    event = json.loads(payload)
    assert json.loads(item)["length"] == len(payload)
    assert json.loads(error_header)["event_id"] == event["event_id"]
    assert event["exception"]["values"][0]["type"] == "DownloadFailed"
    assert event["exception"]["values"][0]["stacktrace"]["frames"] == []
    log = json.loads(sent[1][1])
    assert log["event_id"] == event["event_id"]
    assert log["exit_code"] == 4
    assert log["level"] == "error"
    for _, body, _ in sent:
        assert not any(secret in body for secret in (b"SECRET", b"alice", b"email@example.com", b"test_telemetry.py"))


def test_success_never_creates_issue(monkeypatch):
    enable(monkeypatch)
    with patch.object(telemetry, "_post") as post:
        assert telemetry.observe("about", lambda: 0) == 0
    assert post.call_count == 1
    assert json.loads(post.call_args.args[1])["event"] == "command_completed"


def test_usage_is_warning_not_issue(monkeypatch):
    enable(monkeypatch)
    with patch.object(telemetry, "_post") as post:
        telemetry.emit("command_failed", "setup", exc=UsageError("private"), exit_code=2)
    assert post.call_count == 1
    assert json.loads(post.call_args.args[1])["level"] == "warning"


def test_failures_independent_and_original_exception(monkeypatch):
    enable(monkeypatch)
    original = DownloadFailed("secret")

    def fail():
        raise original

    with patch.object(telemetry, "_post", side_effect=OSError("network unavailable")) as post:
        with pytest.raises(DownloadFailed) as caught:
            telemetry.observe("setup", fail)
    assert caught.value is original
    assert post.call_count == 2


def test_bad_configuration_does_not_break_other_channel(monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv("GB_TELEMETRY_DSN", "invalid")
    with patch.object(telemetry, "_post") as post:
        result = telemetry.emit("command_failed", "setup", exc=RuntimeError())
    assert result == {"errors": False, "analytics": True}
    assert post.call_count == 1
    assert not telemetry.status()["errors_enabled"]


def test_private_token_file(monkeypatch, tmp_path):
    enable(monkeypatch)
    path = tmp_path / "token"
    path.write_text("file-token\n")
    monkeypatch.setenv("GB_TELEMETRY_TOKEN_FILE", str(path))
    assert telemetry._token() == "file-token"
    path.write_text("bad\nheader")
    assert not telemetry.status()["analytics_enabled"]
    path.unlink()
    assert not telemetry.status()["analytics_enabled"]


def test_unknown_inputs_not_sent(monkeypatch):
    enable(monkeypatch)
    with patch.object(telemetry, "_post") as post:
        telemetry.emit("secret", "setup")
        telemetry.emit("command_completed", "secret")
    post.assert_not_called()


def test_no_redirect():
    with pytest.raises(ValueError):
        telemetry._NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example")


def test_bounded_wait(monkeypatch):
    enable(monkeypatch)
    monkeypatch.setattr(telemetry, "_BUDGET", 0.02)
    with patch.object(telemetry, "_post", side_effect=lambda *args: time.sleep(0.15)):
        start = time.monotonic()
        telemetry.emit("command_completed", "about")
        assert time.monotonic() - start < 0.12
        time.sleep(0.2)


def test_thread_failure_isolated(monkeypatch):
    enable(monkeypatch)
    with patch.object(telemetry.threading, "Thread", side_effect=RuntimeError):
        assert not any(telemetry.emit("command_completed", "about").values())


def test_cli_status_offline_and_test_verification(monkeypatch, capsys):
    enable(monkeypatch)
    with patch.object(telemetry, "_post") as post:
        assert cli.main(["--allow-root", "telemetry"]) == 0
        post.assert_not_called()
        assert cli.main(["--allow-root", "telemetry", "--test"]) == 0
    assert post.call_count == 2
    error = json.loads(post.call_args_list[0].args[1].splitlines()[2])
    assert error["environment"] == "verification"
    frames = error["exception"]["values"][0]["stacktrace"]["frames"]
    assert frames[-1]["filename"] == "geekbench7_linux/commands/telemetry.py"
    assert frames[-1]["lineno"] > 0
    assert "test-source-token" not in capsys.readouterr().out


def test_cli_verification_disabled_returns_failure(monkeypatch):
    monkeypatch.setenv("GB_TELEMETRY", "0")
    assert cli.main(["--allow-root", "telemetry", "--test"]) == 1


def test_http_transport_contract():
    with patch.object(telemetry.urllib.request, "build_opener") as build:
        response = build.return_value.open.return_value.__enter__.return_value
        response.status = 202
        telemetry._post(ENDPOINT, b"{}", {"Authorization": "Bearer example"})
        args, kwargs = build.return_value.open.call_args
        assert args[0].method == "POST"
        assert kwargs["timeout"] == 0.4
        response.status = 503
        with pytest.raises(ValueError):
            telemetry._post(ENDPOINT, b"{}", {})


def test_bad_exception_type_and_metadata_failure(monkeypatch):
    enable(monkeypatch)
    exc = type("bad private name", (Exception,), {})()
    assert telemetry._exception(exc)["type"] == "Exception"
    with patch.object(telemetry, "get_version", side_effect=OSError):
        assert not any(telemetry.emit("verification", "verification", exc=exc).values())


def test_error_only_and_analytics_only(monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv("GB_TELEMETRY_ANALYTICS", "0")
    with patch.object(telemetry, "_post") as post:
        result = telemetry.emit("command_failed", "setup", exc=RuntimeError())
    assert result == {"errors": True, "analytics": False}
    assert post.call_count == 1
    assert "sentry_key=testkey" in post.call_args.args[2]["X-Sentry-Auth"]
    monkeypatch.setenv("GB_TELEMETRY_ERRORS", "0")
    monkeypatch.setenv("GB_TELEMETRY_ANALYTICS", "1")
    with patch.object(telemetry, "_post") as post:
        result = telemetry.emit("command_failed", "setup", exc=RuntimeError())
    assert result == {"errors": False, "analytics": True}
    assert post.call_count == 1


def test_benchmark_handoff_precedes_exec_and_keeps_args(monkeypatch, xdg):
    from geekbench7_linux.commands import run
    from geekbench7_linux.paths import Paths

    paths = Paths.from_env()
    paths.geekbench_dir.mkdir(parents=True)
    binary = paths.geekbench_dir / "geekbench7"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    order = []

    def emit(event, command):
        order.append((event, command))

    def execute(path, args):
        order.append("exec")
        assert args == [str(binary), "--unlock", "PRIVATE-LICENSE"]
        raise SystemExit(0)

    monkeypatch.setattr(telemetry, "emit", emit)
    monkeypatch.setattr(run.os, "execv", execute)
    with pytest.raises(SystemExit):
        run.run_with_args(geekbench_args=["--unlock", "PRIVATE-LICENSE"], paths=paths)
    assert order == [("benchmark_handoff", "benchmark"), "exec"]


def test_interrupt_is_not_reported(monkeypatch):
    enable(monkeypatch)

    def interrupt():
        raise KeyboardInterrupt

    with patch.object(telemetry, "_post") as post:
        with pytest.raises(KeyboardInterrupt):
            telemetry.observe("setup", interrupt)
    post.assert_not_called()


@pytest.mark.parametrize("invalid", ["DSN", "ENDPOINT", "TOKEN_FILE"])
def test_cli_verification_requires_every_enabled_channel(monkeypatch, invalid):
    enable(monkeypatch)
    monkeypatch.setenv("GB_TELEMETRY_" + invalid, "invalid")
    with patch.object(telemetry, "_post") as post:
        assert cli.main(["--allow-root", "telemetry", "--test"]) == 1
    assert post.call_count == 1
