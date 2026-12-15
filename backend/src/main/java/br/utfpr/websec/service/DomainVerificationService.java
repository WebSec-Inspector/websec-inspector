package br.utfpr.websec.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;

import javax.naming.NamingEnumeration;
import javax.naming.directory.Attribute;
import javax.naming.directory.Attributes;
import javax.naming.directory.DirContext;
import javax.naming.directory.InitialDirContext;
import java.net.URI;
import java.net.InetSocketAddress;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.ProxySelector;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.HashMap;
import java.util.Hashtable;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * RF03 — comprova a propriedade de um domínio checando, de fato, se o token de
 * verificação foi publicado pelo dono do site: via registro DNS TXT ou via
 * meta tag na home page. Basta um dos dois bater.
 */
@Service
public class DomainVerificationService {

    private static final Logger log = LoggerFactory.getLogger(DomainVerificationService.class);
    private static final Pattern META_TAG_PATTERN = Pattern.compile("<meta\\s+[^>]*>", Pattern.CASE_INSENSITIVE);
    private static final Pattern HTML_COMMENT_PATTERN = Pattern.compile("<!--.*?-->", Pattern.DOTALL);
    private static final Pattern ATTRIBUTE_PATTERN = Pattern.compile(
            "([a-zA-Z_:][a-zA-Z0-9:._-]*)\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|([^\\s>]+))");
    private static final Duration HTTP_TIMEOUT = Duration.ofSeconds(6);
    private static final int MAX_META_RESPONSE_BYTES = 512 * 1024;

    private final HttpClient httpClient;
    private final String dnsProviderUrl;

    @Autowired
    public DomainVerificationService(
            @Value("${websec.scans.egress-proxy-host:}") String proxyHost,
            @Value("${websec.scans.egress-proxy-port:3128}") int proxyPort,
            @Value("${websec.scans.dns-resolver-host:}") String dnsResolverHost,
            @Value("${websec.scans.dns-resolver-port:5353}") int dnsResolverPort) {
        this(buildHttpClient(proxyHost, proxyPort), buildDnsProviderUrl(dnsResolverHost, dnsResolverPort));
    }

    DomainVerificationService(HttpClient httpClient) {
        this(httpClient, null);
    }

    DomainVerificationService(String proxyHost, int proxyPort) {
        this(buildHttpClient(proxyHost, proxyPort), null);
    }

    private DomainVerificationService(HttpClient httpClient, String dnsProviderUrl) {
        this.httpClient = httpClient;
        this.dnsProviderUrl = dnsProviderUrl;
    }

    private static HttpClient buildHttpClient(String proxyHost, int proxyPort) {
        if (proxyHost == null || proxyHost.isBlank()) return null;
        return HttpClient.newBuilder()
                .connectTimeout(HTTP_TIMEOUT)
                .followRedirects(HttpClient.Redirect.NEVER)
                .proxy(ProxySelector.of(new InetSocketAddress(proxyHost, proxyPort)))
                .build();
    }

    private static String buildDnsProviderUrl(String resolverHost, int resolverPort) {
        if (resolverHost == null || resolverHost.isBlank()) return null;
        if (resolverHost.chars().anyMatch(Character::isWhitespace)
                || resolverHost.contains("/") || resolverHost.contains("@")
                || resolverPort < 1 || resolverPort > 65535) {
            throw new IllegalArgumentException("DNS TXT resolver configuration is invalid");
        }
        return "dns://" + resolverHost + ":" + resolverPort;
    }

    public boolean isVerified(String hostname, String token) {
        if (hostname == null || token == null) {
            return false;
        }
        return checkDnsTxt(hostname, token) || checkMetaTag(hostname, token);
    }

    /** Consulta os registros TXT do domínio procurando o token de verificação. */
    private boolean checkDnsTxt(String hostname, String token) {
        if (dnsProviderUrl == null) {
            log.debug("DNS TXT verification disabled: restricted resolver is not configured");
            return false;
        }
        try {
            Hashtable<String, String> env = new Hashtable<>();
            env.put("java.naming.factory.initial", "com.sun.jndi.dns.DnsContextFactory");
            env.put("java.naming.provider.url", dnsProviderUrl);
            env.put("com.sun.jndi.dns.timeout.initial", "3000");
            env.put("com.sun.jndi.dns.timeout.retries", "1");

            DirContext ctx = new InitialDirContext(env);
            try {
                Attributes attrs = ctx.getAttributes(hostname, new String[]{"TXT"});
                Attribute txt = attrs.get("TXT");
                if (txt == null) {
                    return false;
                }
                NamingEnumeration<?> values = txt.getAll();
                while (values.hasMore()) {
                    String value = String.valueOf(values.next()).replaceAll("^\"|\"$", "");
                    if (value.contains(token)) {
                        return true;
                    }
                }
            } finally {
                ctx.close();
            }
        } catch (Exception e) {
            log.debug("Falha ao consultar TXT de {}: {}", hostname, e.getMessage());
        }
        return false;
    }

    /** Busca a home page (https, depois http) sem seguir redirects ou aceitar corpos ilimitados. */
    boolean checkMetaTag(String hostname, String token) {
        if (httpClient == null) {
            log.debug("Verificação por meta tag desabilitada: proxy de egress não configurado");
            return false;
        }
        for (String scheme : List.of("https", "http")) {
            try {
                HttpRequest request = HttpRequest.newBuilder()
                        .uri(URI.create(scheme + "://" + hostname + "/"))
                        .timeout(HTTP_TIMEOUT)
                        .header("Accept", "text/html, application/xhtml+xml;q=0.9")
                        .GET()
                        .build();
                HttpResponse<InputStream> response = httpClient.send(request, HttpResponse.BodyHandlers.ofInputStream());
                try (InputStream body = response.body()) {
                    if (response.statusCode() != 200 || !isHtml(response)) continue;
                    byte[] bytes = readBounded(body);
                    if (bytes.length > MAX_META_RESPONSE_BYTES) continue;
                    if (containsVerificationMeta(new String(bytes, StandardCharsets.UTF_8), token)) return true;
                }
            } catch (Exception e) {
                log.debug("Falha ao buscar {}://{}: {}", scheme, hostname, e.getMessage());
            }
        }
        return false;
    }

    private static boolean isHtml(HttpResponse<?> response) {
        String contentType = response.headers().firstValue("Content-Type").orElse("");
        String mediaType = contentType.split(";", 2)[0].trim().toLowerCase(Locale.ROOT);
        return mediaType.equals("text/html") || mediaType.equals("application/xhtml+xml");
    }

    private static byte[] readBounded(InputStream body) throws java.io.IOException {
        ByteArrayOutputStream result = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        int remaining = MAX_META_RESPONSE_BYTES + 1;
        while (remaining > 0) {
            int read = body.read(buffer, 0, Math.min(buffer.length, remaining));
            if (read < 0) break;
            result.write(buffer, 0, read);
            remaining -= read;
        }
        return result.toByteArray();
    }

    private static boolean containsVerificationMeta(String html, String token) {
        String withoutComments = HTML_COMMENT_PATTERN.matcher(html).replaceAll("");
        Matcher tags = META_TAG_PATTERN.matcher(withoutComments);
        while (tags.find()) {
            Matcher attributes = ATTRIBUTE_PATTERN.matcher(tags.group());
            Map<String, String> values = new HashMap<>();
            while (attributes.find()) {
                String value = attributes.group(2) != null ? attributes.group(2)
                        : attributes.group(3) != null ? attributes.group(3) : attributes.group(4);
                values.put(attributes.group(1).toLowerCase(Locale.ROOT), value);
            }
            if ("websec-verification".equalsIgnoreCase(values.get("name"))
                    && token.equals(values.get("content"))) return true;
        }
        return false;
    }
}
