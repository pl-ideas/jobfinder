from __future__ import annotations

import os
import ipaddress
import select
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


def _allowed_targets() -> set[tuple[str, int]]:
    values = os.environ.get("R0C3A_ALLOWED_TARGETS", "")
    allowed: set[tuple[str, int]] = set()
    for value in values.split(","):
        host, separator, port = value.strip().partition(":")
        if not host or not separator:
            continue
        try:
            allowed.add((host.lower(), int(port)))
        except ValueError:
            continue
    return allowed


ALLOWED_TARGETS = _allowed_targets()
ALLOW_PRIVATE_TARGETS = os.environ.get("R0C3A_ALLOW_PRIVATE_TARGETS") == "1"
PROHIBITED_PRIVATE_NETWORKS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
)


class GatewayHandler(BaseHTTPRequestHandler):
    server_version = "JobFinderR0C3AEgress/1.0"

    def do_CONNECT(self) -> None:  # noqa: N802
        host, separator, port_text = self.path.partition(":")
        if not separator:
            self._deny("CONNECT target must be host:port", status=400)
            return
        try:
            port = int(port_text)
        except ValueError:
            self._deny("CONNECT target port is invalid", status=400)
            return
        self._log_decision("connect_requested", host, port)
        if not _target_allowed(host, port):
            self._log_decision("connect_denied", host, port)
            self._deny("CONNECT target is not allowlisted")
            return
        try:
            upstream = _connect_allowed_target(host, port)
        except OSError:
            self._log_decision("connect_denied", host, port)
            self._deny("CONNECT upstream unavailable", status=502)
            return

        self._log_decision("connect_allowed", host, port)
        self.send_response(200, "Connection Established")
        self.end_headers()
        try:
            self._tunnel(upstream)
        finally:
            upstream.close()

    def do_GET(self) -> None:  # noqa: N802
        target = urlsplit(self.path)
        if target.scheme != "http" or not target.hostname:
            self._deny("absolute http URL required", status=400)
            return
        port = target.port or 80
        hostname = target.hostname.lower()
        self._log_decision("http_requested", hostname, port)
        if not _target_allowed(hostname, port):
            self._log_decision("http_denied", hostname, port)
            self._deny("target is not allowlisted")
            return

        path = target.path or "/"
        if target.query:
            path = f"{path}?{target.query}"
        try:
            with _connect_allowed_target(hostname, port) as upstream:
                request = (
                    f"GET {path} HTTP/1.0\r\n"
                    f"Host: {hostname}:{port}\r\n"
                    "Connection: close\r\n"
                    "User-Agent: jobfinder-r0c3a-gateway\r\n"
                    "\r\n"
                ).encode("ascii")
                upstream.sendall(request)
                while True:
                    chunk = upstream.recv(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            self._log_decision("http_allowed", hostname, port)
        except OSError:
            self._log_decision("http_denied", hostname, port)
            self._deny("upstream unavailable", status=502)

    def log_message(self, format: str, *args: object) -> None:
        # Avoid logging URLs because future requests may contain sensitive query strings.
        print(f"gateway_request client={self.client_address[0]} method={self.command}", flush=True)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        print(f"gateway_decision decision=http_parse_error status={code} method={self.command}", flush=True)
        super().send_error(code, message=message, explain=explain)

    def _deny(self, message: str, *, status: int = 403) -> None:
        body = f"{message}\n".encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _log_decision(self, decision: str, host: str, port: int) -> None:
        safe_host = host.lower().strip("[]")
        print(f"gateway_decision decision={decision} host={safe_host} port={port}", flush=True)

    def _tunnel(self, upstream: socket.socket) -> None:
        sockets = [self.connection, upstream]
        for sock in sockets:
            sock.settimeout(10)
        deadline = 120
        idle = 0
        while idle < deadline:
            readable, _, errored = select.select(sockets, [], sockets, 1.0)
            if errored:
                return
            if not readable:
                idle += 1
                continue
            idle = 0
            for source in readable:
                target = upstream if source is self.connection else self.connection
                data = source.recv(65536)
                if not data:
                    return
                target.sendall(data)


def _target_allowed(host: str, port: int) -> bool:
    normalized = host.lower().strip("[]")
    if _is_ip_literal(normalized):
        return False
    return (normalized, port) in ALLOWED_TARGETS


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _connect_allowed_target(host: str, port: int) -> socket.socket:
    normalized = host.lower().strip("[]")
    infos = socket.getaddrinfo(normalized, port, type=socket.SOCK_STREAM)
    last_error: OSError | None = None
    for family, socktype, proto, _, sockaddr in infos:
        address = ipaddress.ip_address(sockaddr[0])
        if _address_prohibited(address):
            continue
        try:
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(5)
            sock.connect(sockaddr)
            return sock
        except OSError as exc:
            last_error = exc
            try:
                sock.close()
            except OSError:
                pass
    raise last_error or OSError("no permitted resolved addresses")


def _address_prohibited(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ALLOW_PRIVATE_TARGETS and address.is_private:
        return False
    return any(address in network for network in PROHIBITED_PRIVATE_NETWORKS) or (
        address.is_private or address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified
    )


def main() -> int:
    port = int(os.environ.get("R0C3A_GATEWAY_PORT", "8080"))
    if not ALLOWED_TARGETS:
        raise SystemExit("R0C3A_ALLOWED_TARGETS must contain at least one host:port")
    server = ThreadingHTTPServer(("0.0.0.0", port), GatewayHandler)
    print(f"gateway_ready port={port} allowed_count={len(ALLOWED_TARGETS)}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
