"""Test-only socket guard that preserves asyncio's internal wake-up pair."""

import asyncio
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import socket
import unittest
from unittest.mock import patch


@contextmanager
def block_external_network():
    in_socketpair = ContextVar("in_socketpair", default=False)
    original_pair = socket.socketpair
    original_connect = socket.socket.connect

    def socketpair(*args, **kwargs):
        marker = in_socketpair.set(True)
        try:
            return original_pair(*args, **kwargs)
        finally:
            in_socketpair.reset(marker)

    def connect(sock, address):
        # CPython's Windows socketpair uses a numeric loopback TCP connection.
        # An ordinary connect (even to loopback) must still fail during tests.
        if in_socketpair.get() and isinstance(address, tuple) and address[:1] in (
            ("127.0.0.1",), ("::1",),
        ):
            return original_connect(sock, address)
        raise AssertionError("Network is forbidden in offline examples: connect")

    with ExitStack() as guards:
        guards.enter_context(patch.object(socket, "socketpair", new=socketpair))
        guards.enter_context(patch.object(socket.socket, "connect", new=connect))
        for owner, method in (
            (socket, "getaddrinfo"), (socket, "gethostbyname"), (socket, "gethostbyname_ex"),
            (socket, "create_connection"), (socket.socket, "connect_ex"), (socket.socket, "sendto"),
        ):
            guards.enter_context(patch.object(
                owner, method, side_effect=AssertionError(f"Network is forbidden in offline examples: {method}"),
            ))
        yield


class OfflineNetworkGuardTests(unittest.TestCase):
    def test_direct_network_stays_blocked_even_for_loopback(self):
        with block_external_network(), socket.socket() as sock:
            with self.assertRaisesRegex(AssertionError, "connect$"):
                sock.connect(("127.0.0.1", 9))
            with self.assertRaisesRegex(AssertionError, "connect_ex$"):
                sock.connect_ex(("127.0.0.1", 9))
            with self.assertRaisesRegex(AssertionError, "getaddrinfo$"):
                socket.getaddrinfo("example.invalid", 443)
            with self.assertRaisesRegex(AssertionError, "sendto$"):
                sock.sendto(b"test", ("127.0.0.1", 9))

    def test_pair_scope_still_blocks_non_loopback_and_restores_guard_on_error(self):
        def invalid_pair():
            with socket.socket() as sock:
                sock.connect(("192.0.2.1", 9))  # Reserved documentation address.

        with (
            patch.object(socket, "socketpair", new=invalid_pair),
            patch.object(socket.socket, "connect") as real_connect,
            block_external_network(),
        ):
            with self.assertRaisesRegex(AssertionError, "connect$"):
                socket.socketpair()
            with socket.socket() as sock, self.assertRaisesRegex(AssertionError, "connect$"):
                sock.connect(("127.0.0.1", 9))
            real_connect.assert_not_called()

    def test_event_loop_runs_with_the_platform_socketpair(self):
        with block_external_network():
            self.assertEqual(asyncio.run(asyncio.sleep(0, result="offline")), "offline")
