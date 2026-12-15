"""Versioned OWASP Top 10 tags emitted by ZAP's CommonAlertTag metadata."""

# These identifiers are supplied by ZAP rules, not inferred from a title, CWE,
# WASC value, or description. Names follow OWASP's versioned category labels.
# Source: zap-extensions/addOns/commonlib/.../CommonAlertTag.java and the
# linked OWASP Top 10 pages referenced by those tags.
OWASP_TOP_10 = {
    "2025": {
        "A01": "Broken Access Control",
        "A02": "Security Misconfiguration",
        "A03": "Software Supply Chain Failures",
        "A04": "Cryptographic Failures",
        "A05": "Injection",
        "A06": "Insecure Design",
        "A07": "Authentication Failures",
        "A08": "Software or Data Integrity Failures",
        "A09": "Security Logging and Alerting Failures",
        "A10": "Mishandling of Exceptional Conditions",
    },
    "2021": {
        "A01": "Broken Access Control",
        "A02": "Cryptographic Failures",
        "A03": "Injection",
        "A04": "Insecure Design",
        "A05": "Security Misconfiguration",
        "A06": "Vulnerable and Outdated Components",
        "A07": "Identification and Authentication Failures",
        "A08": "Software and Data Integrity Failures",
        "A09": "Security Logging and Monitoring Failures",
        "A10": "Server-Side Request Forgery (SSRF)",
    },
}


def category_from_zap_tags(tags):
    """Return the newest single-version category that ZAP explicitly tagged.

    A single category is returned only when the finding has one explicit tag
    for that version. When both versions are present, 2025 takes precedence;
    ambiguous sets remain unclassified rather than silently selecting one.
    """
    if not isinstance(tags, dict):
        return None
    for version in ("2025", "2021"):
        categories = set()
        prefix = f"OWASP_{version}_"
        for tag in tags:
            if not isinstance(tag, str) or not tag.startswith(prefix):
                continue
            code = tag[len(prefix):]
            if code in OWASP_TOP_10[version]:
                categories.add(code)
        if len(categories) == 1:
            code = next(iter(categories))
            return f"OWASP Top 10 {version} {code}: {OWASP_TOP_10[version][code]}"
        if len(categories) > 1:
            return None
    return None
