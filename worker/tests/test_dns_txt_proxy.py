import socket
import threading
import unittest

import dns.exception
import dns.message
import dns.query
import dns.rcode
import dns.resolver
import dns.rrset
from unittest.mock import MagicMock, patch

from worker.dns_txt_proxy import (
    DnsTxtTcpHandler,
    DnsTxtTcpServer,
    DnsTxtUdpHandler,
    DnsTxtUdpServer,
    DOH_ENDPOINT,
    DnsOverHttpsTxtResolver,
    build_txt_response,
)


class FakeTxtResolver:
    def __init__(self, values=("websec-verify-example-token",)):
        self.values = values
        self.calls = []

    def resolve(self, name, rdtype, **_kwargs):
        self.calls.append((name.to_text(), rdtype))
        query = dns.message.make_query(name, rdtype)
        response = dns.message.make_response(query)
        if self.values:
            response.answer.append(dns.rrset.from_text(
                name.to_text(), 60, "IN", "TXT", *[f'"{value}"' for value in self.values]))
        return type("Answer", (), {"response": response})()


class RaisingResolver:
    def __init__(self, error):
        self.error = error

    def resolve(self, *_args, **_kwargs):
        raise self.error


class DnsTxtProxyTests(unittest.TestCase):
    def test_forwards_only_txt_questions_and_keeps_the_client_id(self):
        resolver = FakeTxtResolver()
        query = dns.message.make_query("example.test", "TXT")
        response = dns.message.from_wire(build_txt_response(query.to_wire(), resolver))
        self.assertEqual(query.id, response.id)
        self.assertEqual(dns.rcode.NOERROR, response.rcode())
        self.assertIn("websec-verify-example-token", response.answer[0].to_text())
        self.assertEqual([("example.test.", dns.rdatatype.TXT)], resolver.calls)

        a_query = dns.message.make_query("example.test", "A")
        refused = dns.message.from_wire(build_txt_response(a_query.to_wire(), resolver))
        self.assertEqual(dns.rcode.REFUSED, refused.rcode())
        self.assertEqual(1, len(resolver.calls))

    def test_returns_nxdomain_and_servfail_for_upstream_errors(self):
        query = dns.message.make_query("missing.example.test", "TXT")
        nxdomain = dns.message.from_wire(build_txt_response(query.to_wire(), RaisingResolver(dns.resolver.NXDOMAIN())))
        self.assertEqual(dns.rcode.NXDOMAIN, nxdomain.rcode())

        timeout = dns.message.from_wire(build_txt_response(query.to_wire(), RaisingResolver(dns.exception.Timeout())))
        self.assertEqual(dns.rcode.SERVFAIL, timeout.rcode())

    def test_udp_and_tcp_listeners_return_txt_records(self):
        for server_type, handler, query_fn in (
            (DnsTxtUdpServer, DnsTxtUdpHandler, dns.query.udp),
            (DnsTxtTcpServer, DnsTxtTcpHandler, dns.query.tcp),
        ):
            resolver = FakeTxtResolver(("token-over-dns",))
            server = server_type(("127.0.0.1", 0), handler, resolver=resolver)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                query = dns.message.make_query("fixture.example.test", "TXT")
                response = query_fn(query, "127.0.0.1", port=server.server_address[1], timeout=2)
                self.assertEqual(dns.rcode.NOERROR, response.rcode())
                self.assertIn("token-over-dns", response.answer[0].to_text())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_rejects_multi_question_and_non_in_queries(self):
        query = dns.message.make_query("example.test", "TXT")
        query.question.append(dns.message.make_query("other.example.test", "TXT").question[0])
        response = dns.message.from_wire(build_txt_response(query.to_wire(), FakeTxtResolver()))
        self.assertEqual(dns.rcode.REFUSED, response.rcode())

    def test_uses_https_through_the_required_egress_proxy(self):
        query = dns.message.make_query("example.test", "TXT")
        http_response = MagicMock()
        http_response.status_code = 200
        session = MagicMock()
        session.__enter__.return_value = session
        http_response.__enter__.return_value = http_response

        def respond_to_post(_url, **kwargs):
            query = dns.message.from_wire(kwargs["data"])
            upstream = dns.message.make_response(query)
            upstream.answer.append(dns.rrset.from_text(
                "example.test.", 60, "IN", "TXT", '"ownership-token"'))
            body = upstream.to_wire()
            http_response.headers = {
                "content-type": "application/dns-message",
                "content-length": str(len(body)),
            }
            http_response.iter_content.return_value = [body]
            return http_response

        session.post.side_effect = respond_to_post

        with patch("worker.dns_txt_proxy.requests.Session", return_value=session):
            answer = DnsOverHttpsTxtResolver("backend-egress", 3128).resolve(
                query.question[0].name, dns.rdatatype.TXT)

        self.assertEqual(dns.rcode.NOERROR, answer.response.rcode())
        session.post.assert_called_once()
        args, kwargs = session.post.call_args
        self.assertEqual(DOH_ENDPOINT, args[0])
        self.assertEqual({"https": "http://backend-egress:3128"}, kwargs["proxies"])
        self.assertFalse(session.trust_env)
        self.assertFalse(kwargs["allow_redirects"])

    def test_requires_proxy_and_rejects_mismatched_doh_response(self):
        query = dns.message.make_query("example.test", "TXT")
        no_proxy = dns.message.from_wire(build_txt_response(
            query.to_wire(), DnsOverHttpsTxtResolver("", 3128)))
        self.assertEqual(dns.rcode.SERVFAIL, no_proxy.rcode())

        http_response = MagicMock()
        http_response.status_code = 200
        session = MagicMock()
        session.__enter__.return_value = session
        http_response.__enter__.return_value = http_response

        def respond_with_another_question(_url, **kwargs):
            sent_query = dns.message.from_wire(kwargs["data"])
            wrong_question = dns.message.make_query(
                "other.test", "TXT", id=sent_query.id)
            mismatched = dns.message.make_response(wrong_question)
            body = mismatched.to_wire()
            http_response.headers = {
                "content-type": "application/dns-message",
                "content-length": str(len(body)),
            }
            http_response.iter_content.return_value = [body]
            return http_response

        session.post.side_effect = respond_with_another_question
        with patch("worker.dns_txt_proxy.requests.Session", return_value=session):
            response = dns.message.from_wire(build_txt_response(
                query.to_wire(), DnsOverHttpsTxtResolver("backend-egress", 3128)))
        self.assertEqual(dns.rcode.SERVFAIL, response.rcode())


if __name__ == "__main__":
    unittest.main()
