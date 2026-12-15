package br.utfpr.websec.exception;

import org.springframework.http.HttpStatus;

public class AiAnalysisException extends RuntimeException {
    private final HttpStatus status;
    private final String code;

    public AiAnalysisException(HttpStatus status, String code, String message) {
        super(message);
        this.status = status;
        this.code = code;
    }

    public HttpStatus getStatus() { return status; }
    public String getCode() { return code; }

    public static AiAnalysisException notConfigured() {
        return new AiAnalysisException(HttpStatus.SERVICE_UNAVAILABLE, "AI_NOT_CONFIGURED",
                "A análise assistida por IA não está habilitada neste ambiente.");
    }

    public static AiAnalysisException scanNotCompleted() {
        return new AiAnalysisException(HttpStatus.CONFLICT, "AI_SCAN_NOT_COMPLETED",
                "A análise por IA fica disponível após a conclusão da varredura.");
    }

    public static AiAnalysisException noFindings() {
        return new AiAnalysisException(HttpStatus.UNPROCESSABLE_ENTITY, "AI_NO_FINDINGS",
                "Esta varredura não possui achados para analisar.");
    }

    public static AiAnalysisException rateLimited() {
        return new AiAnalysisException(HttpStatus.TOO_MANY_REQUESTS, "AI_RATE_LIMITED",
                "A cota gratuita de análise foi atingida. Tente novamente mais tarde.");
    }

    public static AiAnalysisException providerUnavailable() {
        return new AiAnalysisException(HttpStatus.BAD_GATEWAY, "AI_PROVIDER_UNAVAILABLE",
                "O serviço de análise por IA está temporariamente indisponível.");
    }
}
