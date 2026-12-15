package br.utfpr.websec.service;

import br.utfpr.websec.dto.FindingResponse;

import java.util.regex.Pattern;

record AiFindingContext(
        String severity,
        String owaspCategory,
        String title,
        String description,
        String recommendation,
        String cweId,
        String wascId
) {
    private static final Pattern EMAIL = Pattern.compile("(?i)\\b[\\w.+-]+@[\\w.-]+\\.[A-Z]{2,}\\b");
    private static final Pattern URL = Pattern.compile("(?i)\\bhttps?://[^\\s<>\\\"]+");
    private static final Pattern HOSTNAME = Pattern.compile(
            "(?i)(?<![\\p{L}\\p{N}.-])(?:localhost(?![\\p{L}\\p{N}.-])|(?:[\\p{L}\\p{N}](?:[\\p{L}\\p{N}-]{0,61}[\\p{L}\\p{N}])?\\.)+(?:[\\p{L}]{2,63}|xn--[a-z0-9-]{2,59})(?![\\p{L}\\p{N}.-]))(?::\\d{1,5})?(?:/[^\\s<>]*)?");
    private static final Pattern IPV4 = Pattern.compile(
            "\\b(?:\\d{1,3}\\.){3}\\d{1,3}(?::\\d{1,5})?(?:/[^\\s<>]*)?");
    private static final Pattern IPV6 = Pattern.compile(
            "(?i)(?<![0-9a-f:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?:%[a-z0-9_.-]+)?(?::\\d{1,5})?(?:/[^\\s<>]*)?(?![0-9a-f:])");

    AiFindingContext {
        severity = safe(severity, 24);
        owaspCategory = safe(owaspCategory, 120);
        title = safe(title, 180);
        description = safe(description, 900);
        recommendation = safe(recommendation, 700);
        cweId = safe(cweId, 32);
        wascId = safe(wascId, 32);
    }

    static AiFindingContext from(FindingResponse finding) {
        return new AiFindingContext(
                finding.severity(),
                finding.owaspCategory(),
                finding.title(),
                finding.description(),
                finding.recommendation(),
                finding.cweId(),
                finding.wascId());
    }

    private static String safe(String value, int maxLength) {
        if (value == null || value.isBlank()) return "";
        String safe = EMAIL.matcher(value).replaceAll("[e-mail removido]");
        safe = URL.matcher(safe).replaceAll("[URL removida]");
        safe = HOSTNAME.matcher(safe).replaceAll("[domínio removido]");
        safe = IPV4.matcher(safe).replaceAll("[IP removido]");
        safe = IPV6.matcher(safe).replaceAll("[IP removido]");
        safe = safe.replaceAll("[\\p{Cntrl}&&[^\\r\\n\\t]]", " ")
                .replaceAll("[\\t\\r\\n]+", " ")
                .replaceAll("\\s{2,}", " ")
                .trim();
        return safe.length() <= maxLength ? safe : safe.substring(0, maxLength);
    }
}
