"""W1 setup regression coverage beside the independently recorded real wire-budget RED.

The wire benchmark supplies the latency oracle. These cases retain real TCP, TLS, identity pinning
and owner admission while checking successful delivery and cleanup if socket configuration fails.
"""

from __future__ import annotations

import errno
import shutil
import socket
import ssl
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest

from superbrain.cli_api.loopback import LoopbackClient, LoopbackTransportError
from superbrain.core.errors import ErrorCode
from superbrain.core.kernel import ToolCommand
from tests.support.inc2_transport import TransportTemplate, create_transport_template, open_test_loopback_transport


@pytest.fixture(scope="module")
def tcp_template() -> Iterator[TransportTemplate]:
    template = create_transport_template("t9-tcp-setup")
    try:
        yield template
    finally:
        shutil.rmtree(template.base_dir, ignore_errors=True)


def test_health_delivers_through_real_tls_after_connection_setup(tcp_template: TransportTemplate) -> None:
    with open_test_loopback_transport(tcp_template, name="tcp-health") as harness:
        result = harness.open_client().call(
            harness.make_target(),
            ToolCommand("get_health", {"schema_version": "2.0", "deep": False}, token=tcp_template.cred.token),
        )
        assert result["ok"] is True
        data = result.get("data")
        assert isinstance(data, dict) and data["store_id"] == tcp_template.store_id
        assert harness.submit_count == 1


def test_socket_configuration_failure_releases_slot_before_tls_and_next_connection_succeeds(
    tcp_template: TransportTemplate, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    with open_test_loopback_transport(tcp_template, name="tcp-option-failure") as harness:
        failed = threading.Event()
        released = threading.Event()
        server_tls_wraps: list[bool] = []
        original_option = socket.socket.setsockopt
        original_wrap = ssl.SSLContext.wrap_socket
        original_release = harness.server._release_conn
        canary = "SYNTHETIC_SOCKET_OPTION_FAILURE_R26"

        def set_option(sock: socket.socket, level: int, option: int, value: Any, *rest: Any) -> None:
            if (
                threading.current_thread().name.startswith("superbrain-loopback-conn-")
                and level == socket.IPPROTO_TCP and option == socket.TCP_NODELAY
            ):
                failed.set()
                raise OSError(errno.EIO, canary)
            original_option(sock, level, option, value, *rest)

        def wrap(context: ssl.SSLContext, *args: Any, **kwargs: Any) -> ssl.SSLSocket:
            if kwargs.get("server_side") and threading.current_thread().name.startswith("superbrain-loopback-conn-"):
                server_tls_wraps.append(True)
            return original_wrap(context, *args, **kwargs)

        def release(
            conn_id: int, raw: socket.socket | None, secured: ssl.SSLSocket | None, *, drain: bool,
        ) -> None:
            original_release(conn_id, raw, secured, drain=drain)
            released.set()

        command = ToolCommand(
            "get_health", {"schema_version": "2.0", "deep": False}, token=tcp_template.cred.token,
        )
        client = harness.open_client()
        target = harness.make_target()
        with monkeypatch.context() as hooks:
            hooks.setattr(socket.socket, "setsockopt", set_option)
            hooks.setattr(ssl.SSLContext, "wrap_socket", wrap)
            hooks.setattr(harness.server, "_release_conn", release)
            with pytest.raises(LoopbackTransportError) as refused:
                client.call(target, command)
            assert failed.is_set(), "socket configuration fault was not exercised"
            assert refused.value.request_may_have_run is False
            assert released.wait(1.0), "failed setup did not release its connection slot"
            assert server_tls_wraps == [] and harness.submit_count == 0
            with harness.server._lock:
                assert harness.server._active_slots == 0
                assert harness.server._slot_owners == set()
                assert harness.server._workers == {} and harness.server._sockets == {}
            assert canary not in caplog.text

        result = client.call(target, command)
        assert result["ok"] is True and harness.submit_count == 1
        data = result.get("data")
        assert isinstance(data, dict) and data["store_id"] == tcp_template.store_id


def test_loopback_client_connect_sets_tcp_nodelay_before_connect(
    tcp_template: TransportTemplate, monkeypatch: pytest.MonkeyPatch
) -> None:
    with open_test_loopback_transport(tcp_template, name="tcp-client-nodelay") as harness:
        client = harness.open_client()
        target = harness.make_target()
        client_tid = threading.get_ident()
        events: list[tuple[Any, ...]] = []
        observed_in_connect: list[int] = []
        orig_setsockopt = socket.socket.setsockopt
        orig_connect = socket.socket.connect

        def trace_setsockopt(sock: socket.socket, level: int, option: int, value: Any, *rest: Any) -> None:
            if threading.get_ident() == client_tid:
                events.append(("setsockopt", id(sock), level, option, value))
            orig_setsockopt(sock, level, option, value, *rest)

        def trace_connect(sock: socket.socket, address: Any) -> None:
            if threading.get_ident() == client_tid:
                observed_in_connect.append(sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))
                events.append(("connect", id(sock), address))
            orig_connect(sock, address)

        with monkeypatch.context() as hooks:
            hooks.setattr(socket.socket, "setsockopt", trace_setsockopt)
            hooks.setattr(socket.socket, "connect", trace_connect)
            result = client.call(
                target,
                ToolCommand("get_health", {"schema_version": "2.0", "deep": False}, token=tcp_template.cred.token),
            )

        assert result["ok"] is True
        connect_events = [
            (idx, ev[1])
            for idx, ev in enumerate(events)
            if ev[0] == "connect" and ev[2] == ("127.0.0.1", target.endpoint.port)
        ]
        assert len(connect_events) == 1, events
        connect_idx, client_sock_id = connect_events[0]
        assert any(
            idx < connect_idx
            and ev == ("setsockopt", client_sock_id, socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for idx, ev in enumerate(events)
        ), f"client TCP_NODELAY=1 must be set before connect(); events={events}"
        assert observed_in_connect and observed_in_connect[0] != 0, "TCP_NODELAY was disabled during connect()"


@pytest.mark.parametrize(
    ("caller_waits_1s", "code"), [(False, ErrorCode.DAEMON_UNAVAILABLE), (True, ErrorCode.DEADLINE_EXCEEDED)]
)
def test_a_port_that_takes_no_connection_is_a_closed_brain(
    tcp_template: TransportTemplate, monkeypatch: pytest.MonkeyPatch, caller_waits_1s: bool, code: ErrorCode
) -> None:
    """Windows needs two seconds to report a closed port, as long as the client waits; only the caller's own end of
    time is ``deadline_exceeded``."""
    with open_test_loopback_transport(tcp_template, name="tcp-client-closed") as harness:
        target = harness.make_target()
        now = [time.monotonic_ns()]
        deadline = now[0] + 1_000_000_000 if caller_waits_1s else None

        def no_answer(_sock: socket.socket, _address: Any) -> None:
            now[0] += 2_000_000_000
            raise TimeoutError("timed out")

        monkeypatch.setattr(socket.socket, "connect", no_answer)
        with pytest.raises(LoopbackTransportError) as caught:
            LoopbackClient(monotonic_ns=lambda: now[0]).connect(target, deadline)
    assert caught.value.code is code and caught.value.request_may_have_run is False
