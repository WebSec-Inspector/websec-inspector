-- Histórico de tentativas de envio por e-mail: uma linha por tentativa concluída.
-- Guarda apenas códigos sanitizados; nunca senha, host ou resposta do servidor SMTP.
CREATE TABLE IF NOT EXISTS report_email_deliveries (
    id bigserial PRIMARY KEY,
    report_id bigint NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    scan_id bigint NOT NULL,
    generation_version integer NOT NULL,
    pdf_key varchar(255) NOT NULL,
    attempt integer NOT NULL CHECK (attempt >= 1),
    recipient varchar(255) NOT NULL,
    status varchar(16) NOT NULL CHECK (status IN ('SENT','RETRY','FAILED')),
    failure_code varchar(64),
    attempted_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS report_email_deliveries_report_idx ON report_email_deliveries(report_id,id);
