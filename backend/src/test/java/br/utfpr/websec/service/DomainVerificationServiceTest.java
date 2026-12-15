package br.utfpr.websec.service;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class DomainVerificationServiceTest {
    private HttpServer server;

    @AfterEach
    void stopServer() {
        if (server != null) server.stop(0);
    }

    @Test
    void acceptsOnlyAnExactVerificationMetaTagInAnHtmlResponse() throws Exception {
        startServer(exchange -> respond(exchange, 200, "text/html; charset=UTF-8",
                "<html><head><META content='token-123' name='websec-verification'></head></html>"));

        assertTrue(service().checkMetaTag(host(), "token-123"));
    }

    @Test
    void doesNotFollowRedirectsOrAcceptAMetaTagInAComment() throws Exception {
        AtomicInteger redirectRequests = new AtomicInteger();
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            exchange.getResponseHeaders().add("Location", "/redirected");
            exchange.sendResponseHeaders(302, -1);
            exchange.close();
        });
        server.createContext("/redirected", exchange -> {
            redirectRequests.incrementAndGet();
            respond(exchange, 200, "text/html",
                    "<!-- <meta name=\"websec-verification\" content=\"token-123\"> -->");
        });
        server.start();

        assertFalse(service().checkMetaTag(host(), "token-123"));
        org.junit.jupiter.api.Assertions.assertEquals(0, redirectRequests.get());
    }

    @Test
    void rejectsOversizedVerificationResponses() throws Exception {
        String body = "<meta name=\"websec-verification\" content=\"token-123\">"
                + "x".repeat(512 * 1024);
        startServer(exchange -> respond(exchange, 200, "text/html", body));

        assertFalse(service().checkMetaTag(host(), "token-123"));
    }

    @Test
    void metadataVerificationFailsClosedWhenSafeProxyIsNotConfigured() throws Exception {
        startServer(exchange -> respond(exchange, 200, "text/html",
                "<meta name=\"websec-verification\" content=\"token-123\">"));

        DomainVerificationService withoutProxy = new DomainVerificationService("", 3128);

        assertFalse(withoutProxy.checkMetaTag(host(), "token-123"));
    }

    @Test
    void dnsProofFailsClosedWhenRestrictedResolverIsNotConfigured() {
        DomainVerificationService withoutResolver = new DomainVerificationService("", 3128);

        assertFalse(withoutResolver.isVerified("example.invalid", "token-123"));
    }

    private DomainVerificationService service() {
        return new DomainVerificationService(HttpClient.newBuilder()
                .connectTimeout(Duration.ofMillis(300))
                .followRedirects(HttpClient.Redirect.NEVER)
                .build());
    }

    private String host() {
        return "127.0.0.1:" + server.getAddress().getPort();
    }

    private void startServer(com.sun.net.httpserver.HttpHandler handler) throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", handler);
        server.start();
    }

    private static void respond(com.sun.net.httpserver.HttpExchange exchange, int status,
                                String contentType, String body) throws IOException {
        byte[] bytes = body.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", contentType);
        exchange.sendResponseHeaders(status, bytes.length);
        try (var output = exchange.getResponseBody()) {
            output.write(bytes);
        }
    }
}
