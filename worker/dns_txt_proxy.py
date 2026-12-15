"""Bounded internal DNS TXT forwarder for domain ownership proofs.

The application container has no direct internet route. This listener accepts
only TXT questions on its internal Docker network and resolves them from the
egress sidecar's network namespace.
"""
import logging
import os
import re
import socketserver
import threading

import dns.exception
import dns.flags
import dns.opcode
import dns.message
import dns.rcode
import dns.resolver
import dns.rdatatype
import dns.rdataclass
import requests

LOG = logging.getLogger("dns_txt_proxy")
MAX_DNS_MESSAGE_BYTES = 4096
MAX_UDP_RESPONSE_BYTES = 1232
UPSTREAM_TIMEOUT_SECONDS = 5
DOH_ENDPOINT = "https://cloudflare-dns.com/dns-query"


class DnsOverHttpsError(RuntimeError):
    pass


class DnsAnswer:
    def __init__(self, response):
        self.response = response


class DnsOverHttpsTxtResolver:
    """Resolve TXT records through the dedicated public egress proxy."""

    def __init__(self, proxy_host, proxy_port):
        self.proxy_host = proxy_host.strip() if proxy_host else ""
        self.proxy_port = int(proxy_port)

    @classmethod
    def from_environment(cls):
        return cls(
            os.getenv("DNS_TXT_EGRESS_PROXY_HOST", ""),
            os.getenv("DNS_TXT_EGRESS_PROXY_PORT", "3128"),
        )

    def resolve(self, name, rdtype, *, search=False, lifetime=None, raise_on_no_answer=True):
        del search, raise_on_no_answer
        if rdtype != dns.rdatatype.TXT:
            raise DnsOverHttpsError("only TXT queries are supported")
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+", self.proxy_host)
                or not 1 <= self.proxy_port <= 65535):
            raise DnsOverHttpsError("restricted egress proxy is not configured")

        query = dns.message.make_query(name, dns.rdatatype.TXT)
        proxy_url = f"http://{self.proxy_host}:{self.proxy_port}"
        timeout = lifetime or UPSTREAM_TIMEOUT_SECONDS
        payload = bytearray()
        with requests.Session() as session:
            session.trust_env = False
            with session.post(
                DOH_ENDPOINT,
                data=query.to_wire(),
                headers={
                    "accept": "application/dns-message",
                    "content-type": "application/dns-message",
                    "accept-encoding": "identity",
                },
                proxies={"https": proxy_url},
                timeout=timeout,
                allow_redirects=False,
                stream=True,
            ) as response:
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if response.status_code != 200 or content_type != "application/dns-message":
                    raise DnsOverHttpsError("restricted DNS-over-HTTPS request failed")
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > MAX_DNS_MESSAGE_BYTES:
                    raise DnsOverHttpsError("DNS-over-HTTPS response exceeds the size limit")
                for chunk in response.iter_content(chunk_size=1024):
                    if not chunk:
                        continue
                    payload.extend(chunk)
                    if len(payload) > MAX_DNS_MESSAGE_BYTES:
                        raise DnsOverHttpsError("DNS-over-HTTPS response exceeds the size limit")

        upstream_response = dns.message.from_wire(bytes(payload))
        if (upstream_response.id != query.id
                or upstream_response.question != query.question
                or not upstream_response.flags & dns.flags.QR):
            raise dns.exception.FormError("DNS-over-HTTPS response does not match the query")
        return DnsAnswer(upstream_response)


def _new_response(query, code=None):
    response = dns.message.make_response(query)
    if code is not None:
        response.set_rcode(code)
    return response


def build_txt_response(packet, resolver=None, *, udp=False):
    """Forward one IN/TXT question and reject every other query type."""
    query = dns.message.from_wire(packet, one_rr_per_rrset=False, ignore_trailing=False)
    response = _new_response(query)
    if query.opcode() != dns.opcode.QUERY or len(query.question) != 1:
        response.set_rcode(dns.rcode.REFUSED)
    else:
        question = query.question[0]
        if question.rdtype != dns.rdatatype.TXT or question.rdclass != dns.rdataclass.IN:
            response.set_rcode(dns.rcode.REFUSED)
        else:
            try:
                upstream = resolver or DnsOverHttpsTxtResolver.from_environment()
                answer = upstream.resolve(
                    question.name,
                    dns.rdatatype.TXT,
                    search=False,
                    lifetime=UPSTREAM_TIMEOUT_SECONDS,
                    raise_on_no_answer=False,
                )
                upstream_response = answer.response
                response.set_rcode(upstream_response.rcode())
                response.answer.extend(upstream_response.answer)
                response.authority.extend(upstream_response.authority)
            except dns.resolver.NXDOMAIN:
                response.set_rcode(dns.rcode.NXDOMAIN)
            except (dns.exception.DNSException, DnsOverHttpsError,
                    requests.RequestException, OSError, TimeoutError, ValueError):
                response.set_rcode(dns.rcode.SERVFAIL)

    max_size = MAX_UDP_RESPONSE_BYTES if udp else MAX_DNS_MESSAGE_BYTES
    return response.to_wire(max_size=max_size)


class _BoundedThreadingMixin:
    daemon_threads = True

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(int(os.getenv("DNS_TXT_MAX_CONNECTIONS", "32")))
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class DnsTxtUdpServer(_BoundedThreadingMixin, socketserver.ThreadingUDPServer):
    allow_reuse_address = True

    def __init__(self, server_address, handler, bind_and_activate=True, resolver=None):
        self.resolver = resolver
        super().__init__(server_address, handler, bind_and_activate)


class DnsTxtTcpServer(_BoundedThreadingMixin, socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, server_address, handler, bind_and_activate=True, resolver=None):
        self.resolver = resolver
        super().__init__(server_address, handler, bind_and_activate)


class DnsTxtUdpHandler(socketserver.BaseRequestHandler):
    def handle(self):
        packet, connection = self.request
        if len(packet) > MAX_DNS_MESSAGE_BYTES:
            return
        try:
            response = build_txt_response(packet, self.server.resolver, udp=True)
            connection.sendto(response, self.client_address)
        except (dns.exception.DNSException, OSError, ValueError):
            LOG.warning("Dropped malformed DNS TXT request")


def _read_exact(connection, size):
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ConnectionError("incomplete DNS-over-TCP message")
        data.extend(chunk)
    return bytes(data)


class DnsTxtTcpHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        try:
            size = int.from_bytes(_read_exact(self.request, 2), "big")
            if size == 0 or size > MAX_DNS_MESSAGE_BYTES:
                return
            packet = _read_exact(self.request, size)
            response = build_txt_response(packet, self.server.resolver)
            self.request.sendall(len(response).to_bytes(2, "big") + response)
        except (dns.exception.DNSException, OSError, ValueError, ConnectionError):
            LOG.warning("Dropped malformed DNS-over-TCP TXT request")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    host = os.getenv("DNS_TXT_LISTEN_HOST", "0.0.0.0")
    port = int(os.getenv("DNS_TXT_LISTEN_PORT", "5353"))
    udp = DnsTxtUdpServer((host, port), DnsTxtUdpHandler)
    tcp = DnsTxtTcpServer((host, port), DnsTxtTcpHandler)
    threading.Thread(target=tcp.serve_forever, daemon=True).start()
    LOG.info("Internal DNS TXT resolver listening on %s:%s (UDP/TCP)", host, port)
    try:
        udp.serve_forever()
    finally:
        udp.server_close()
        tcp.shutdown()
        tcp.server_close()


if __name__ == "__main__":
    main()
