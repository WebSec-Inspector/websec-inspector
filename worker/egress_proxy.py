"""Fail-closed HTTP CONNECT proxy for scanner traffic.

Each request is resolved once, checked against globally routable address ranges,
and connected to that exact address. This keeps redirects and DNS rebinding on
the same validation path as the original scan target.
"""
from dataclasses import dataclass
import ipaddress
import logging
import os
import select
import socket
import socketserver
import threading
from urllib.parse import urlsplit

LOG = logging.getLogger("scan_egress")
SAFE_PORTS = {80, 443}
MAX_HEADER_BYTES = 64 * 1024
RELAY_IDLE_TIMEOUT_SECONDS = 60
CONNECT_TIMEOUT_SECONDS = 8
DEV_FIXTURE_TARGETS = {
    ("host.docker.internal", 80, False),
    ("host.docker.internal", 443, True),
    ("juice-shop", 3000, False),
}

BLOCKED_SPECIAL_PURPOSE_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "192.0.0.0/24",       # IETF protocol assignments, including anycast exceptions.
    "192.88.99.0/24",     # Deprecated 6to4 relay anycast.
    "64:ff9b::/96",       # Well-known NAT64 embeds IPv4 destinations.
    "64:ff9b:1::/48",     # Local-use NAT64.
    "2001::/23",          # IETF protocol assignments and transition mechanisms.
    "2001:3::/32",        # Automatic Multicast Tunneling anycast.
    "2001:4:112::/48",    # AS112 anycast.
    "2001:20::/28",       # ORCHIDv2 identifiers.
    "2002::/16",          # 6to4 embeds IPv4 destinations.
    "3fff::/20",          # IPv6 documentation range.
))


class EgressDenied(ValueError):
    pass


class ProxyRequestError(ValueError):
    pass


class Socks5RequestError(ProxyRequestError):
    def __init__(self, message, reply_code=1):
        super().__init__(message)
        self.reply_code = reply_code


@dataclass(frozen=True)
class ProxyRequest:
    method: str
    host: str
    port: int
    is_connect: bool
    upstream_request: bytes
    initial_body: bytes


def is_public_address(value):
    address = value if isinstance(value, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else ipaddress.ip_address(value)
    if not address.is_global or address.is_reserved:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return False
    return not any(address.version == network.version and address in network
                   for network in BLOCKED_SPECIAL_PURPOSE_NETWORKS)


def _address_records(host, port, resolver):
    try:
        records = resolver(host, port, type=socket.SOCK_STREAM)
    except (OSError, socket.gaierror) as exc:
        raise EgressDenied("destination resolution failed") from exc
    addresses = []
    for family, _socktype, _protocol, _canonical, sockaddr in records:
        raw = sockaddr[0].split("%", 1)[0]
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise EgressDenied("resolver returned an invalid address") from exc
        if not is_public_address(address):
            raise EgressDenied("destination includes a non-public address")
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise EgressDenied("destination has no usable address")
    return addresses


def resolve_destination(host, port, *, is_connect=False, allow_dev_fixture=False, resolver=None):
    """Return one pinned, public address or reject the destination.

    The sole private-address exception is the local development fixture, and it
    is an exact hostname/port match which cannot be enabled by production config.
    """
    normalized_host = host.rstrip(".").lower()
    if not normalized_host or any(char in normalized_host for char in "\r\n/\\@"):
        raise EgressDenied("invalid destination host")
    if not 1 <= port <= 65535:
        raise EgressDenied("invalid destination port")

    lookup = resolver or socket.getaddrinfo
    if allow_dev_fixture and (normalized_host, port, is_connect) in DEV_FIXTURE_TARGETS:
        try:
            records = lookup(normalized_host, port, type=socket.SOCK_STREAM)
            address = ipaddress.ip_address(records[0][4][0].split("%", 1)[0])
        except (IndexError, OSError, ValueError) as exc:
            raise EgressDenied("development fixture is unavailable") from exc
        if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
            raise EgressDenied("development fixture host mapping is invalid")
        return address

    if port not in SAFE_PORTS or (is_connect and port != 443):
        raise EgressDenied("destination port is not allowed")
    return _address_records(normalized_host, port, lookup)[0]


def parse_proxy_request(raw_header, initial_body=b""):
    """Parse an HTTP/1 proxy request and return the upstream request to forward."""
    try:
        lines = raw_header.decode("iso-8859-1").split("\r\n")
        method, target, version = lines[0].split(" ", 2)
    except (UnicodeDecodeError, ValueError, IndexError) as exc:
        raise ProxyRequestError("malformed request line") from exc
    if version not in {"HTTP/1.0", "HTTP/1.1"}:
        raise ProxyRequestError("unsupported HTTP version")

    if method.upper() == "CONNECT":
        authority = urlsplit("//" + target)
        if not authority.hostname or authority.path or authority.query or authority.fragment or authority.username:
            raise ProxyRequestError("malformed CONNECT authority")
        try:
            port = authority.port or 443
        except ValueError as exc:
            raise ProxyRequestError("malformed CONNECT port") from exc
        return ProxyRequest(method, authority.hostname, port, True, b"", b"")

    uri = urlsplit(target)
    if uri.scheme.lower() != "http" or not uri.hostname or uri.username or uri.password:
        raise ProxyRequestError("only absolute HTTP URLs and CONNECT are supported")
    try:
        port = uri.port or 80
    except ValueError as exc:
        raise ProxyRequestError("malformed destination port") from exc
    path = uri.path or "/"
    if uri.query:
        path += "?" + uri.query
    request_lines = [f"{method} {path} {version}"]
    for line in lines[1:]:
        if not line:
            continue
        header_name, separator, _header_value = line.partition(":")
        if not separator:
            raise ProxyRequestError("malformed request header")
        normalized_name = header_name.strip().lower()
        if normalized_name in {"proxy-connection", "proxy-authorization", "connection"}:
            continue
        if normalized_name == "host":
            continue
        request_lines.append(line)
    formatted_host = f"[{uri.hostname}]" if ":" in uri.hostname else uri.hostname
    authority = formatted_host if uri.port is None else f"{formatted_host}:{port}"
    request_lines.append(f"Host: {authority}")
    request_lines.append("Connection: close")
    upstream_request = ("\r\n".join(request_lines) + "\r\n\r\n").encode("iso-8859-1")
    return ProxyRequest(method, uri.hostname, port, False, upstream_request, initial_body)


def read_request_header(connection):
    data = bytearray()
    delimiter = b"\r\n\r\n"
    while delimiter not in data:
        if len(data) >= MAX_HEADER_BYTES:
            raise ProxyRequestError("request headers are too large")
        chunk = connection.recv(min(4096, MAX_HEADER_BYTES - len(data)))
        if not chunk:
            raise ProxyRequestError("incomplete request headers")
        data.extend(chunk)
    boundary = data.index(delimiter)
    end = boundary + len(delimiter)
    return bytes(data[:end]), bytes(data[end:])


def open_destination(address, port, timeout=CONNECT_TIMEOUT_SECONDS):
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    upstream = socket.socket(family, socket.SOCK_STREAM)
    upstream.settimeout(timeout)
    upstream.connect((str(address), port))
    upstream.settimeout(None)
    return upstream


def relay(client, upstream):
    while True:
        readable, _, _ = select.select([client, upstream], [], [], RELAY_IDLE_TIMEOUT_SECONDS)
        if not readable:
            return
        for source in readable:
            data = source.recv(65536)
            if not data:
                return
            destination = upstream if source is client else client
            destination.sendall(data)


def _read_exact(connection, size):
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise Socks5RequestError("incomplete SOCKS5 request")
        data.extend(chunk)
    return bytes(data)


def read_socks5_connect(connection):
    """Negotiate unauthenticated SOCKS5 and return a CONNECT host and port."""
    version, method_count = _read_exact(connection, 2)
    if version != 5 or method_count == 0:
        raise Socks5RequestError("unsupported SOCKS version or empty method list")
    methods = _read_exact(connection, method_count)
    if 0 not in methods:
        connection.sendall(b"\x05\xff")
        raise Socks5RequestError("SOCKS5 authentication is not supported")
    connection.sendall(b"\x05\x00")

    version, command, reserved, address_type = _read_exact(connection, 4)
    if version != 5 or reserved != 0:
        raise Socks5RequestError("malformed SOCKS5 request")
    if command != 1:
        raise Socks5RequestError("only SOCKS5 CONNECT is supported", reply_code=7)

    if address_type == 1:
        host = socket.inet_ntop(socket.AF_INET, _read_exact(connection, 4))
    elif address_type == 3:
        length = _read_exact(connection, 1)[0]
        if length == 0:
            raise Socks5RequestError("empty SOCKS5 domain", reply_code=8)
        try:
            host = _read_exact(connection, length).decode("ascii")
        except UnicodeDecodeError as exc:
            raise Socks5RequestError("SOCKS5 domain must use IDNA ASCII", reply_code=8) from exc
    elif address_type == 4:
        host = socket.inet_ntop(socket.AF_INET6, _read_exact(connection, 16))
    else:
        raise Socks5RequestError("unsupported SOCKS5 address type", reply_code=8)

    port = int.from_bytes(_read_exact(connection, 2), "big")
    return host, port


def send_socks5_reply(connection, reply_code):
    # The bound address is deliberately unspecified; no destination address is disclosed.
    connection.sendall(bytes((5, reply_code, 0, 1, 0, 0, 0, 0, 0, 0)))


class EgressProxyHandler(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        client.settimeout(10)
        upstream = None
        try:
            raw_header, initial_body = read_request_header(client)
            request = parse_proxy_request(raw_header, initial_body)
            allow_fixture = self.server.allow_dev_fixture
            address = resolve_destination(request.host, request.port,
                                          is_connect=request.is_connect,
                                          allow_dev_fixture=allow_fixture)
            upstream = open_destination(address, request.port)
            if request.is_connect:
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            else:
                upstream.sendall(request.upstream_request)
                if request.initial_body:
                    upstream.sendall(request.initial_body)
            relay(client, upstream)
        except EgressDenied as exc:
            LOG.warning("Blocked scanner egress request: %s", exc)
            self._respond(client, 403, "Forbidden")
        except ProxyRequestError:
            self._respond(client, 400, "Bad Request")
        except (OSError, TimeoutError):
            self._respond(client, 502, "Bad Gateway")
        finally:
            if upstream is not None:
                upstream.close()

    @staticmethod
    def _respond(client, status, reason):
        try:
            client.sendall(f"HTTP/1.1 {status} {reason}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        except OSError:
            pass


class EgressProxyServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, address, handler, allow_dev_fixture=False):
        self.allow_dev_fixture = allow_dev_fixture
        self._connection_slots = threading.BoundedSemaphore(int(os.getenv("SCAN_EGRESS_MAX_CONNECTIONS", "64")))
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self._connection_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._connection_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connection_slots.release()


class Socks5EgressProxyHandler(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        client.settimeout(10)
        upstream = None
        try:
            host, port = read_socks5_connect(client)
            address = resolve_destination(
                host,
                port,
                is_connect=(port == 443),
                allow_dev_fixture=self.server.allow_dev_fixture,
            )
            upstream = open_destination(address, port)
            send_socks5_reply(client, 0)
            client.settimeout(None)
            relay(client, upstream)
        except EgressDenied as exc:
            LOG.warning("Blocked SOCKS5 egress request: %s", exc)
            send_socks5_reply(client, 2)
        except Socks5RequestError as exc:
            try:
                send_socks5_reply(client, exc.reply_code)
            except OSError:
                pass
        except (OSError, TimeoutError):
            try:
                send_socks5_reply(client, 5)
            except OSError:
                pass
        finally:
            if upstream is not None:
                upstream.close()


class Socks5EgressProxyServer(EgressProxyServer):
    pass


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    host = os.getenv("SCAN_EGRESS_LISTEN_HOST", "0.0.0.0")
    port = int(os.getenv("SCAN_EGRESS_LISTEN_PORT", "3128"))
    allow_dev_fixture = os.getenv("SCAN_EGRESS_ALLOW_DEV_FIXTURE", "false").lower() == "true"
    server = EgressProxyServer((host, port), EgressProxyHandler, allow_dev_fixture=allow_dev_fixture)
    LOG.info("Scanner egress proxy listening on %s:%s; development fixture allowlist=%s",
             host, port, allow_dev_fixture)
    socks_server = None
    if os.getenv("SCAN_EGRESS_SOCKS_ENABLED", "false").lower() == "true":
        socks_host = os.getenv("SCAN_EGRESS_SOCKS_LISTEN_HOST", host)
        socks_port = int(os.getenv("SCAN_EGRESS_SOCKS_LISTEN_PORT", "1080"))
        socks_server = Socks5EgressProxyServer((socks_host, socks_port), Socks5EgressProxyHandler,
                                               allow_dev_fixture=allow_dev_fixture)
        threading.Thread(target=socks_server.serve_forever, daemon=True).start()
        LOG.info("Scanner SOCKS5 egress proxy listening on %s:%s", socks_host, socks_port)
    try:
        server.serve_forever()
    finally:
        if socks_server is not None:
            socks_server.shutdown()
            socks_server.server_close()
        server.server_close()


if __name__ == "__main__":
    main()
