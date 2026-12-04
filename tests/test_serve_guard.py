"""serve exits 1 before binding when the token, home, host, or port is wrong."""

from __future__ import annotations

import pytest

from harness import HOME_ID, SERVICE_TOKEN, assert_serve_rejected, run_serve


def test_missing_token_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve", "--host", "127.0.0.1", "--port", "8300"],
        SMART_HOME_HOME_ID=HOME_ID,
    )
    assert_serve_rejected(result, {"SMART_HOME_TOKEN"})


def test_empty_token_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve"],
        SMART_HOME_TOKEN="",
        SMART_HOME_HOME_ID=HOME_ID,
    )
    assert_serve_rejected(result, {"SMART_HOME_TOKEN"})


def test_missing_home_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve", "--host", "127.0.0.1", "--port", "8300"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
    )
    assert_serve_rejected(result, {"SMART_HOME_HOME_ID"})
    assert SERVICE_TOKEN not in result.stdout + result.stderr
    assert SERVICE_TOKEN[:8] not in result.stdout + result.stderr


def test_empty_home_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID="",
    )
    assert_serve_rejected(result, {"SMART_HOME_HOME_ID"})


def test_both_identity_vars_missing(tmp_path):
    result = run_serve(tmp_path, ["serve"])
    assert_serve_rejected(result, {"SMART_HOME_TOKEN", "SMART_HOME_HOME_ID"})


@pytest.mark.parametrize(
    "host",
    ["0.0.0.0", "192.168.1.10", "10.0.0.8", "172.16.0.5", "127.0.0.2", "127.255.255.254", "localhost", "::1"],
)
def test_rejected_hosts_do_not_listen(tmp_path, host):
    result = run_serve(
        tmp_path,
        ["serve", "--host", host, "--port", "8300"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID=HOME_ID,
    )
    assert_serve_rejected(result, {"SMART_HOME_BIND"})
    assert host not in result.stdout + result.stderr
    assert SERVICE_TOKEN not in result.stdout + result.stderr


@pytest.mark.parametrize("port", ["80", "8301", "18300", "0", "abc"])
def test_rejected_ports_do_not_listen(tmp_path, port):
    result = run_serve(
        tmp_path,
        ["serve", "--host", "127.0.0.1", "--port", port],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID=HOME_ID,
    )
    assert_serve_rejected(result, {"SMART_HOME_PORT"})
    assert port not in result.stdout + result.stderr


def test_env_bind_other_than_loopback_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID=HOME_ID,
        SMART_HOME_BIND="0.0.0.0",
    )
    assert_serve_rejected(result, {"SMART_HOME_BIND"})
    assert "0.0.0.0" not in result.stdout + result.stderr


def test_env_port_other_than_8300_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID=HOME_ID,
        SMART_HOME_PORT="18300",
    )
    assert_serve_rejected(result, {"SMART_HOME_PORT"})
    assert "18300" not in result.stdout + result.stderr


def test_env_lan_address_does_not_listen(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID=HOME_ID,
        SMART_HOME_BIND="192.168.0.20",
    )
    assert_serve_rejected(result, {"SMART_HOME_BIND"})
    assert "192.168.0.20" not in result.stdout + result.stderr


def test_bad_host_and_missing_token_names_both(tmp_path):
    result = run_serve(
        tmp_path,
        ["serve", "--host", "0.0.0.0"],
        SMART_HOME_HOME_ID=HOME_ID,
    )
    assert_serve_rejected(result, {"SMART_HOME_TOKEN", "SMART_HOME_BIND"})
    assert "0.0.0.0" not in result.stderr
