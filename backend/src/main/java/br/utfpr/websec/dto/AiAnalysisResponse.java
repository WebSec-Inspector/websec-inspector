package br.utfpr.websec.dto;

import java.time.Instant;

public record AiAnalysisResponse(
        Long scanId,
        String provider,
        String model,
        Instant generatedAt,
        int analyzedFindings,
        int omittedFindings,
        String analysis
) {}
