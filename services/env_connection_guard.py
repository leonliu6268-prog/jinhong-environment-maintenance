"""Bound TCP resources without changing sensor payloads or database policy."""
import asyncio
import logging
import math
import os
import socket


LOG = logging.getLogger(__name__)


def enable_keepalive(transport):
    sock = transport.get_extra_info("socket")
    if sock is None:
        return
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPINTVL", 20),
                            ("TCP_KEEPCNT", 3)):
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    except OSError as error:
        LOG.warning("TCP keepalive unavailable: %s", error)


class ConnectionPool:
    """One pool per listening event loop, with room below the 1024 FD limit."""
    def __init__(self, idle_seconds=300, max_connections=128, max_per_peer=32):
        if not math.isfinite(idle_seconds) or idle_seconds <= 0:
            raise ValueError("idle_seconds must be positive and finite")
        if not 1 <= max_per_peer <= max_connections <= 256:
            raise ValueError("require 1 <= per-peer <= total <= 256")
        self.idle_seconds = idle_seconds
        self.max_connections = max_connections
        self.max_per_peer = max_per_peer
        self.connections = set()

    @classmethod
    def from_environment(cls):
        return cls(
            float(os.getenv("ENV_TCP_IDLE_TIMEOUT_SEC", "300")),
            int(os.getenv("ENV_TCP_MAX_CONNECTIONS", "128")),
            int(os.getenv("ENV_TCP_MAX_PER_PEER", "32")),
        )

    def admit(self, protocol):
        # Timers may be overdue after a slow callback. Reap expired clients
        # before enforcing capacity; never evict a healthy active client.
        now = protocol.loop.time()
        for client in tuple(self.connections):
            if now - client.last_seen >= self.idle_seconds:
                client.close("idle timeout")
        peers = sum(c.peer_host == protocol.peer_host for c in self.connections)
        if len(self.connections) >= self.max_connections or peers >= self.max_per_peer:
            return False
        self.connections.add(protocol)
        return True


class ManagedTCPProtocol(asyncio.Protocol):
    def __init__(self, pool):
        self.pool = pool
        self.transport = None
        self.idle_handle = None
        self.accepted = False

    def connection_made(self, transport):
        self.loop = asyncio.get_running_loop()
        self.transport = transport
        self.peername = transport.get_extra_info("peername")
        self.peer_host = self.peername[0] if self.peername else "unknown"
        self.last_seen = self.loop.time()
        self.accepted = self.pool.admit(self)
        if not self.accepted:
            LOG.warning("TCP connection limit reached; rejecting %s", self.peername)
            transport.abort()
            return
        enable_keepalive(transport)
        self._arm_idle_timer()

    def _arm_idle_timer(self):
        if self.idle_handle is not None:
            self.idle_handle.cancel()
        self.idle_handle = self.loop.call_later(self.pool.idle_seconds, self._expire)

    def _expire(self):
        self.idle_handle = None
        if self.accepted:
            elapsed = self.loop.time() - self.last_seen
            if elapsed >= self.pool.idle_seconds:
                self.close("idle timeout")
            else:
                self.idle_handle = self.loop.call_later(
                    self.pool.idle_seconds - elapsed, self._expire
                )

    def touch(self, data):
        if not self.accepted or not data:
            return False
        self.last_seen = self.loop.time()
        self._arm_idle_timer()
        return True

    def _release(self):
        self.accepted = False
        self.pool.connections.discard(self)
        if self.idle_handle is not None:
            self.idle_handle.cancel()
            self.idle_handle = None

    def close(self, reason):
        LOG.info("Closing TCP connection %s: %s", self.peername, reason)
        self._release()
        if self.transport is not None:
            # Receiver sockets carry no response backlog. Abort ensures stale
            # sockets release their FD even if a peer never completes a close.
            self.transport.abort()

    def eof_received(self):
        self.close("peer EOF")
        return False

    def connection_lost(self, exc):
        self._release()
        self.transport = None
