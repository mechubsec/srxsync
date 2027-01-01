"""Both real transports against a loopback NETCONF server (no device).

Covers host key verification and the order of RPCs on the push path. The rustez
cases need the `[rust]` extra and are skipped without it.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Iterator
from pathlib import Path

import paramiko
import pytest
from lxml import etree

from srxsync.transport import make_transport
from srxsync.transport.base import Transport, TransportError
from tests.fake_netconf import FakeNetconf

TRANSPORTS = [
    "pyez",
    pytest.param(
        "rustez",
        marks=pytest.mark.skipif(
            importlib.util.find_spec("rustez") is None, reason="rustez extra not installed"
        ),
    ),
]


@pytest.fixture
def known_hosts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".ssh").mkdir()
    return tmp_path / ".ssh" / "known_hosts"


@pytest.fixture
def serve() -> Iterator[Callable[..., FakeNetconf]]:
    servers: list[FakeNetconf] = []

    def _start(**kwargs: object) -> FakeNetconf:
        servers.append(FakeNetconf(**kwargs))  # type: ignore[arg-type]
        return servers[-1]

    yield _start
    for server in servers:
        server.close()


def _connect(name: str, server: FakeNetconf) -> Transport:
    transport = make_transport(name)()
    transport.connect("127.0.0.1", "svc", password="FAKEPASS", port=server.port)
    return transport


@pytest.mark.parametrize("name", TRANSPORTS)
@pytest.mark.parametrize("state", ["no file", "unknown", "changed"])
def test_unverified_host_key_is_refused(
    serve: Callable[..., FakeNetconf], known_hosts: Path, name: str, state: str
) -> None:
    server = serve()
    if state == "unknown":
        known_hosts.write_text("")
    if state == "changed":
        known_hosts.write_text(server.known_hosts_line(paramiko.ECDSAKey.generate()))

    with pytest.raises(TransportError) as info:
        _connect(name, server)

    assert "host key" in str(info.value)
    assert f"ssh -p {server.port}" in str(info.value)
    assert server.rpcs == []


@pytest.mark.parametrize("name", TRANSPORTS)
def test_revoked_host_key_is_refused(
    serve: Callable[..., FakeNetconf], known_hosts: Path, name: str
) -> None:
    server = serve()
    known_hosts.write_text(server.known_hosts_line() + "@revoked " + server.known_hosts_line())

    with pytest.raises(TransportError, match="known_hosts"):
        _connect(name, server)
    assert server.rpcs == []


@pytest.mark.parametrize("name", TRANSPORTS)
def test_known_host_key_connects(
    serve: Callable[..., FakeNetconf], known_hosts: Path, name: str
) -> None:
    server = serve()
    known_hosts.write_text(server.known_hosts_line())

    _connect(name, server).close()

    assert server.rpcs


def _push(name: str, server: FakeNetconf) -> None:
    """The orchestrator's push sequence, including its rollback on failure."""
    payload = etree.fromstring("<configuration><system><ntp/></system></configuration>")
    transport = _connect(name, server)
    try:
        transport.load(payload, "merge")
        transport.commit_confirmed(5)
        transport.confirm()
    except TransportError as error:
        assert "SECRET" not in str(error)
        transport.rollback()
    finally:
        transport.close()


def _changes(server: FakeNetconf) -> list[str]:
    """The RPCs that lock or change configuration, by name."""
    names = []
    for line in server.rpcs:
        if line.startswith(("get-", "close-session")):
            continue
        if line.startswith("load-configuration") and "rollback=0" in line:
            names.append("rollback")
        elif "confirmed" in line:
            names.append("commit-confirmed")
        else:
            names.append(line.split("/")[0].split(" ")[0])
    return names


RUSTEZ_ONLY = TRANSPORTS[1:]


@pytest.mark.parametrize("name", RUSTEZ_ONLY)
@pytest.mark.parametrize(
    ("fail", "expected"),
    [
        (
            None,
            ["lock", "load-configuration", "commit-confirmed", "commit-configuration", "unlock"],
        ),
        (
            "load-configuration action",
            ["lock", "load-configuration", "rollback", "unlock", "discard-changes"],
        ),
        (
            "commit/confirmed",
            [
                "lock",
                "load-configuration",
                "commit-confirmed",
                "rollback",
                "unlock",
                "discard-changes",
            ],
        ),
        (
            "commit-configuration",
            [
                "lock",
                "load-configuration",
                "commit-confirmed",
                "commit-configuration",
                "rollback",
                "unlock",
                "discard-changes",
            ],
        ),
    ],
)
def test_rustez_push_rpc_order(
    serve: Callable[..., FakeNetconf],
    known_hosts: Path,
    name: str,
    fail: str | None,
    expected: list[str],
) -> None:
    server = serve(fail=fail)
    known_hosts.write_text(server.known_hosts_line())

    _push(name, server)

    assert _changes(server) == expected
    if fail is None:
        assert any("confirm-timeout=300" in line for line in server.rpcs)


@pytest.mark.parametrize("name", RUSTEZ_ONLY)
def test_rustez_failed_lock_discards_nothing(
    serve: Callable[..., FakeNetconf], known_hosts: Path, name: str
) -> None:
    """Another session holds the candidate: we must not discard its edits."""
    server = serve(fail="lock/")
    known_hosts.write_text(server.known_hosts_line())

    with pytest.raises(TransportError):
        _connect(name, server)

    assert _changes(server) == ["lock"]


@pytest.mark.parametrize("name", RUSTEZ_ONLY)
def test_rustez_cluster_loads_into_a_private_database(
    serve: Callable[..., FakeNetconf], known_hosts: Path, name: str
) -> None:
    server = serve(cluster=True)
    known_hosts.write_text(server.known_hosts_line())

    _push(name, server)

    assert _changes(server) == [
        "lock",
        "open-configuration",
        "load-configuration",
        "commit-confirmed",
        "commit-configuration",
        "close-configuration",
        "unlock",
    ]
