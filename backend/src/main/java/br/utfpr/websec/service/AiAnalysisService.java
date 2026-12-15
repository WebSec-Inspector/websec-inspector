package br.utfpr.websec.service;

import br.utfpr.websec.dto.AiAnalysisResponse;
import br.utfpr.websec.dto.AiCapabilityResponse;
import br.utfpr.websec.dto.FindingResponse;
import br.utfpr.websec.dto.ScanResponse;
import br.utfpr.websec.exception.AiAnalysisException;
import br.utfpr.websec.model.ScanAiAnalysis;
import br.utfpr.websec.repository.ScanAiAnalysisRepository;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.util.Comparator;
import java.util.List;
import java.util.concurrent.locks.ReentrantLock;

@Service
public class AiAnalysisService {
    static final String PROMPT_VERSION = "scan-findings-v1";
    static final String PROVIDER = "GROQ";
    private static final int LOCK_COUNT = 64;
    private static final int MAX_FINDINGS_PER_ANALYSIS = 10;
    private static final ReentrantLock[] SCAN_LOCKS = createLocks();

    private final ScanService scanService;
    private final ScanAiAnalysisRepository analysisRepository;
    private final GroqChatClient groqChatClient;
    private final boolean enabled;
    private final int maxFindings;

    public AiAnalysisService(ScanService scanService,
                             ScanAiAnalysisRepository analysisRepository,
                             GroqChatClient groqChatClient,
                             @Value("${websec.ai.enabled:false}") boolean enabled,
                             @Value("${websec.ai.max-findings:10}") int maxFindings) {
        this.scanService = scanService;
        this.analysisRepository = analysisRepository;
        this.groqChatClient = groqChatClient;
        this.enabled = enabled;
        this.maxFindings = Math.max(1, Math.min(maxFindings, MAX_FINDINGS_PER_ANALYSIS));
    }

    public AiCapabilityResponse capability() {
        return new AiCapabilityResponse(enabled && groqChatClient.isReady(), PROVIDER, groqChatClient.model());
    }

    public AiAnalysisResponse analyze(String userEmail, Long scanId) {
        ScanResponse scan = scanService.getScan(userEmail, scanId);
        if (!"COMPLETED".equals(scan.status())) throw AiAnalysisException.scanNotCompleted();
        if (scan.findings() == null || scan.findings().isEmpty()) throw AiAnalysisException.noFindings();

        ReentrantLock lock = SCAN_LOCKS[(Long.hashCode(scanId) & (LOCK_COUNT - 1))];
        lock.lock();
        try {
            ScanAiAnalysis cached = analysisRepository.findByScanIdAndPromptVersion(scanId, PROMPT_VERSION)
                    .orElse(null);
            if (cached != null) return response(cached);
            if (!enabled || !groqChatClient.isReady()) throw AiAnalysisException.notConfigured();

            List<FindingResponse> selected = scan.findings().stream()
                    .sorted(Comparator.comparingInt((FindingResponse finding) -> severityOrder(finding.severity()))
                            .thenComparing(finding -> safeTitle(finding.title())))
                    .limit(maxFindings)
                    .toList();
            List<AiFindingContext> contexts = selected.stream().map(AiFindingContext::from).toList();
            int omitted = Math.max(0, scan.findings().size() - selected.size());
            String analysis = groqChatClient.analyze(contexts, omitted);

            ScanAiAnalysis saved = analysisRepository.save(new ScanAiAnalysis(
                    scanId, PROVIDER, groqChatClient.model(), PROMPT_VERSION,
                    analysis, selected.size(), omitted));
            return response(saved);
        } finally {
            lock.unlock();
        }
    }

    private static AiAnalysisResponse response(ScanAiAnalysis analysis) {
        return new AiAnalysisResponse(analysis.getScanId(), analysis.getProvider(), analysis.getModel(),
                analysis.getCreatedAt(), analysis.getFindingCount(), analysis.getOmittedFindingCount(),
                analysis.getAnalysis());
    }

    private static int severityOrder(String severity) {
        return switch (severity == null ? "" : severity.toUpperCase()) {
            case "CRITICAL" -> 0;
            case "HIGH" -> 1;
            case "MEDIUM" -> 2;
            case "LOW" -> 3;
            case "INFORMATIONAL" -> 4;
            default -> 5;
        };
    }

    private static String safeTitle(String title) {
        return title == null ? "" : title;
    }

    private static ReentrantLock[] createLocks() {
        ReentrantLock[] locks = new ReentrantLock[LOCK_COUNT];
        for (int i = 0; i < locks.length; i++) locks[i] = new ReentrantLock();
        return locks;
    }
}
