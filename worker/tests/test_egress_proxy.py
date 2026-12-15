import ipaddress
import socket
import threading
import unittest

from worker.egress_proxy import (
    EgressDenied,
    ProxyRequestError,
    is_public_address,
    parse_proxy_request,
    read_socks5_connect,
    resolve_destination,
    Socks5EgressProxyHandler,
    Socks5EgressProxyServer,
)


def resolver_for(*addresses):
    def resolve(host, port, type):
        records = []
        for value in addresses:
            address = ipaddress.ip_address(value)
            family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
            sockaddr = (str(address), port, 0, 0) if family == socket.AF_INET6 else (str(address), port)
            records.append((family, socket.SOCK_STREAM, 6, "", sockaddr))
        return records
    return resolve


class EgressProxyTests(unittest.TestCase):
    def test_allows_and_pins_a_public_dns_answer(self):
        address = resolve_destination("example.test", 443, is_connect=True,
                                      resolver=resolver_for("93.184.216.34"))
        self.assertEqual(ipaddress.ip_address("93.184.216.34"), address)

    def test_rejects_private_loopback_link_local_and_ipv6_local_addresses(self):
        for value in ("10.0.0.8", "127.0.0.1", "169.254.169.254", "192.168.1.10",
                      "100.64.0.1", "::1", "fc00::2", "fe80::1", "::ffff:127.0.0.1",
                      "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::1"):
            with self.subTest(value=value):
                self.assertFalse(is_public_address(value))
                with self.assertRaises(EgressDenied):
                    resolve_destination("scanner-target.test", 443, is_connect=True,
                                        resolver=resolver_for(value))

    def test_rejects_special_purpose_addresses_even_when_python_marks_them_global(self):
        for value in ("192.0.0.9", "192.0.0.10", "192.88.99.1", "2001:3::1",
                      "2001:4:112::1", "2001:20::1", "5f00::1"):
            with self.subTest(value=value):
                with self.assertRaises(EgressDenied):
                    resolve_destination("special-purpose.test", 443, is_connect=True,
                                        resolver=resolver_for(value))

    def test_rejects_mixed_public_and_private_dns_answers(self):
        with self.assertRaises(EgressDenied):
            resolve_destination("scanner-target.test", 443, is_connect=True,
                                resolver=resolver_for("93.184.216.34", "10.0.0.12"))

    def test_only_http_ports_are_allowed(self):
        for port in (22, 3000, 8080, 8443):
            with self.subTest(port=port), self.assertRaises(EgressDenied):
                resolve_destination("example.test", port, resolver=resolver_for("93.184.216.34"))
        with self.assertRaises(EgressDenied):
            resolve_destination("example.test", 80, is_connect=True,
                                resolver=resolver_for("93.184.216.34"))

    def test_dev_fixture_exception_requires_exact_host_port_and_flag(self):
        resolve = resolver_for("172.18.0.1")
        with self.assertRaises(EgressDenied):
            resolve_destination("host.docker.internal", 443, is_connect=True, resolver=resolve)
        with self.assertRaises(EgressDenied):
            resolve_destination("host.docker.internal", 3001, allow_dev_fixture=True, resolver=resolve)
        self.assertEqual(ipaddress.ip_address("172.18.0.1"),
                         resolve_destination("host.docker.internal", 443, allow_dev_fixture=True,
                                             is_connect=True, resolver=resolve))
        self.assertEqual(ipaddress.ip_address("172.18.0.1"),
                         resolve_destination("juice-shop", 3000, allow_dev_fixture=True, resolver=resolve))
        with self.assertRaises(EgressDenied):
            resolve_destination("another.internal", 3000, allow_dev_fixture=True, resolver=resolve)
        with self.assertRaises(EgressDenied):
            resolve_destination("host.docker.internal", 80, allow_dev_fixture=True,
                                is_connect=True, resolver=resolve)

    def test_parses_connect_and_rewrites_absolute_http_requests(self):
        connect = parse_proxy_request(b"CONNECT example.test:443 HTTP/1.1\r\nHost: example.test:443\r\n\r\n")
        self.assertTrue(connect.is_connect)
        self.assertEqual(("example.test", 443), (connect.host, connect.port))

        request = parse_proxy_request(
            b"GET http://example.test:8080/a?q=1 HTTP/1.1\r\nHost: wrong.test\r\n"
            b"Proxy-Connection: keep-alive\r\n\r\n")
        self.assertEqual(("example.test", 8080), (request.host, request.port))
        self.assertIn(b"GET /a?q=1 HTTP/1.1", request.upstream_request)
        self.assertNotIn(b"Proxy-Connection", request.upstream_request)
        self.assertIn(b"Host: example.test:8080", request.upstream_request)
        self.assertNotIn(b"Host: wrong.test", request.upstream_request)
        self.assertIn(b"Connection: close", request.upstream_request)

    def test_rejects_non_http_request_shapes_and_userinfo(self):
        for raw in (b"GET /relative HTTP/1.1\r\nHost: example.test\r\n\r\n",
                    b"GET http://user:pass@example.test/ HTTP/1.1\r\n\r\n"):
            with self.subTest(raw=raw), self.assertRaises(ProxyRequestError):
                parse_proxy_request(raw)
        private_tunnel = parse_proxy_request(b"CONNECT 10.0.0.1:443 HTTP/1.1\r\n\r\n")
        with self.assertRaises(EgressDenied):
            resolve_destination(private_tunnel.host, private_tunnel.port,
                                is_connect=True, resolver=resolver_for("10.0.0.1"))

    def test_socks5_negotiates_no_auth_and_parses_domain_ipv4_and_ipv6(self):
        requests = (
            (b"\x05\x01\x00\x05\x01\x00\x03\x0cexample.test\x01\xbb", ("example.test", 443)),
            (b"\x05\x01\x00\x05\x01\x00\x01\x5d\xb8\xd8\x22\x00\x50", ("93.184.216.34", 80)),
            (b"\x05\x01\x00\x05\x01\x00\x04\x20\x01\x0d\xb8" + b"\x00" * 11 + b"\x01\x01\xbb",
             ("2001:db8::1", 443)),
        )
        for payload, expected in requests:
            with self.subTest(expected=expected):
                server, client = socket.socketpair()
                try:
                    client.sendall(payload)
                    self.assertEqual(expected, read_socks5_connect(server))
                    self.assertEqual(b"\x05\x00", client.recv(2))
                finally:
                    server.close()
                    client.close()

    def test_socks5_rejects_authentication_commands_and_private_destinations(self):
        server, client = socket.socketpair()
        try:
            client.sendall(b"\x05\x01\x02")
            with self.assertRaises(ValueError):
                read_socks5_connect(server)
            self.assertEqual(b"\x05\xff", client.recv(2))
        finally:
            server.close()
            client.close()

        server = Socks5EgressProxyServer(("127.0.0.1", 0), Socks5EgressProxyHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.server_address, timeout=2) as client:
                client.sendall(b"\x05\x01\x00")
                self.assertEqual(b"\x05\x00", client.recv(2))
                client.sendall(b"\x05\x01\x00\x01\x7f\x00\x00\x01\x00\x50")
                reply = client.recv(10)
                self.assertEqual(2, reply[1])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
