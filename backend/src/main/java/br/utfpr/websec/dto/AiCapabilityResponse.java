package br.utfpr.websec.dto;

public record AiCapabilityResponse(
        boolean available,
        String provider,
        String model
) {}
