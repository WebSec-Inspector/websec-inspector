package br.utfpr.websec.service;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import br.utfpr.websec.exception.AiAnalysisException;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class GroqChatClientTest {
    private HttpServer server;

    @AfterEach
    void stopServer() {
        if (server != null) server.stop(0);
    }

    @Test
    void sendsOnlySanitizedFindingMetadataAndReturnsPlainProviderContent() throws Exception {
        AtomicReference<String> requestBody = new AtomicReference<>();
        AtomicReference<String> authorization = new AtomicReference<>();
        startServer(200, "{\"choices\":[{\"message\":{\"content\":\"Resumo\\nPrioridades\\nPróximas ações\"}}]}",
                requestBody, authorization);

        GroqChatClient client = client();
        String result = client.analyze(List.of(new AiFindingContext(
                "HIGH", "OWASP Top 10 2025 A05", "Cabeçalho inseguro",
                "Host cliente.example.invalid/recurso; URL https://cliente.example.invalid/login "
                        + "em 192.0.2.10 e [2001:db8::1] usuario@exemplo.com",
                "Configurar cabeçalhos seguros", "79", "15")), 0);

        assertEquals("Resumo\nPrioridades\nPróximas ações", result);
        assertEquals("Bearer test-secret", authorization.get());
        assertTrue(requestBody.get().contains("Cabeçalho inseguro"));
        assertTrue(requestBody.get().contains("[URL removida]"));
        assertTrue(requestBody.get().contains("[domínio removido]"));
        assertTrue(requestBody.get().contains("[IP removido]"));
        assertTrue(requestBody.get().contains("[e-mail removido]"));
        assertFalse(requestBody.get().contains("cliente.example.invalid"));
        assertFalse(requestBody.get().contains("192.0.2.10"));
        assertFalse(requestBody.get().contains("2001:db8::1"));
        assertFalse(requestBody.get().contains("usuario@exemplo.com"));
        assertFalse(requestBody.get().contains("affectedUrl"));
        assertFalse(requestBody.get().contains("evidence"));
        assertFalse(requestBody.get().contains("test-secret"));
        assertTrue(requestBody.get().contains("Não altere nem estime a severidade ZAP ou CVSS"));
    }

    @Test
    void mapsProviderRateLimitsWithoutReturningTheProviderBody() throws Exception {
        startServer(429, "private provider rate limit details", new AtomicReference<>(), new AtomicReference<>());

        AiAnalysisException error = assertThrows(AiAnalysisException.class,
                () -> client().analyze(List.of(new AiFindingContext("HIGH", "OWASP", "title", "desc", "fix", "79", "15")), 0));

        assertEquals("AI_RATE_LIMITED", error.getCode());
        assertFalse(error.getMessage().contains("private provider"));
    }

    private GroqChatClient client() {
        return new GroqChatClient("test-secret", "qwen/qwen3.8-27b",
                HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(1)).build(),
                new ObjectMapper(), Duration.ofSeconds(5),
                URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/chat/completions"));
    }

    private void startServer(int status, String body, AtomicReference<String> requestBody,
                             AtomicReference<String> authorization) throws Exception {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/chat/completions", exchange -> {
            requestBody.set(new String(exchange.getRequestBody().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8));
            authorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            byte[] bytes = body.getBytes(java.nio.charset.StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            try (var output = exchange.getResponseBody()) {
                output.write(bytes);
            }
        });
        server.start();
    }
}
