package br.utfpr.websec.model;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.UniqueConstraint;

import java.time.Instant;

@Entity
@Table(name = "scan_ai_analyses", uniqueConstraints = @UniqueConstraint(
        name = "uk_scan_ai_analyses_scan_prompt", columnNames = {"scan_id", "prompt_version"}))
public class ScanAiAnalysis {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "scan_id", nullable = false)
    private Long scanId;

    @Column(nullable = false, length = 32)
    private String provider;

    @Column(nullable = false, length = 120)
    private String model;

    @Column(name = "prompt_version", nullable = false, length = 48)
    private String promptVersion;

    @Column(nullable = false, columnDefinition = "text")
    private String analysis;

    @Column(name = "finding_count", nullable = false)
    private int findingCount;

    @Column(name = "omitted_finding_count", nullable = false)
    private int omittedFindingCount;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt = Instant.now();

    protected ScanAiAnalysis() {}

    public ScanAiAnalysis(Long scanId, String provider, String model, String promptVersion,
                          String analysis, int findingCount, int omittedFindingCount) {
        this.scanId = scanId;
        this.provider = provider;
        this.model = model;
        this.promptVersion = promptVersion;
        this.analysis = analysis;
        this.findingCount = findingCount;
        this.omittedFindingCount = omittedFindingCount;
    }

    public Long getId() { return id; }
    public Long getScanId() { return scanId; }
    public String getProvider() { return provider; }
    public String getModel() { return model; }
    public String getPromptVersion() { return promptVersion; }
    public String getAnalysis() { return analysis; }
    public int getFindingCount() { return findingCount; }
    public int getOmittedFindingCount() { return omittedFindingCount; }
    public Instant getCreatedAt() { return createdAt; }
}
