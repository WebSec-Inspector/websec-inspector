CREATE TABLE scan_ai_analyses (
    id bigserial PRIMARY KEY,
    scan_id bigint NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    provider varchar(32) NOT NULL CHECK (provider = 'GROQ'),
    model varchar(120) NOT NULL,
    prompt_version varchar(48) NOT NULL,
    analysis text NOT NULL,
    finding_count integer NOT NULL CHECK (finding_count BETWEEN 1 AND 20),
    omitted_finding_count integer NOT NULL CHECK (omitted_finding_count >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uk_scan_ai_analyses_scan_prompt UNIQUE (scan_id, prompt_version)
);
