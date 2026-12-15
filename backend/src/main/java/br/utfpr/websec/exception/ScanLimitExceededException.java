package br.utfpr.websec.exception;

public class ScanLimitExceededException extends RuntimeException {
    private final String code;
    private final int limit;

    public ScanLimitExceededException(String code, String message, int limit) {
        super(message);
        this.code = code;
        this.limit = limit;
    }

    public String getCode() { return code; }
    public int getLimit() { return limit; }
}
