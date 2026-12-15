package br.utfpr.websec.service;

import br.utfpr.websec.dto.FindingResponse;
import br.utfpr.websec.dto.ScanResponse;
import br.utfpr.websec.exception.AiAnalysisException;
import br.utfpr.websec.model.ScanAiAnalysis;
import br.utfpr.websec.repository.ScanAiAnalysisRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.List;
import java.util.Optional;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyList;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class AiAnalysisServiceTest {
    private ScanService scanService;
    private ScanAiAnalysisRepository repository;
    private GroqChatClient client;

    @BeforeEach
    void setUp() {
        scanService = mock(ScanService.class);
        repository = mock(ScanAiAnalysisRepository.class);
        client = mock(GroqChatClient.class);
        when(client.model()).thenReturn("qwen/qwen3.8-27b");
        when(client.isReady()).thenReturn(true);
        when(repository.findByScanIdAndPromptVersion(42L, AiAnalysisService.PROMPT_VERSION))
                .thenReturn(Optional.empty());
        when(repository.save(any())).thenAnswer(invocation -> invocation.getArgument(0));
    }

    @Test
    void returnsThePersistedAnalysisWithoutConsumingProviderQuotaAgain() {
        when(scanService.getScan("owner@example.test", 42L)).thenReturn(scan("COMPLETED", List.of(finding(1, "HIGH", "Header"))));
        when(repository.findByScanIdAndPromptVersion(42L, AiAnalysisService.PROMPT_VERSION))
                .thenReturn(Optional.of(new ScanAiAnalysis(42L, "GROQ", "qwen/qwen3.8-27b",
                        AiAnalysisService.PROMPT_VERSION, "Cached answer", 1, 0)));
        AiAnalysisService service = new AiAnalysisService(scanService, repository, client, false, 10);

        var result = service.analyze("owner@example.test", 42L);

        assertEquals("Cached answer", result.analysis());
        assertEquals(1, result.analyzedFindings());
        verify(client, never()).analyze(anyList(), anyInt());
    }

    @Test
    void limitsInputToTheHighestSeverityFindingsAndPersistsTheGeneratedResult() {
        when(scanService.getScan("owner@example.test", 42L)).thenReturn(scan("COMPLETED", List.of(
                finding(1, "MEDIUM", "Medium finding"),
                finding(2, "CRITICAL", "Critical finding"),
                finding(3, "HIGH", "High finding"))));
        when(client.analyze(anyList(), anyInt())).thenAnswer(invocation -> {
            @SuppressWarnings("unchecked")
            List<AiFindingContext> findings = invocation.getArgument(0);
            assertEquals(List.of("Critical finding", "High finding"),
                    findings.stream().map(AiFindingContext::title).toList());
            assertEquals(1, ((Integer) invocation.getArgument(1)).intValue());
            return "Prioridades de correção";
        });
        AiAnalysisService service = new AiAnalysisService(scanService, repository, client, true, 2);

        var result = service.analyze("owner@example.test", 42L);

        assertEquals("Prioridades de correção", result.analysis());
        assertEquals(2, result.analyzedFindings());
        assertEquals(1, result.omittedFindings());
        verify(repository).save(any(ScanAiAnalysis.class));
    }

    @Test
    void rejectsAnUnfinishedScanBeforeContactingTheProvider() {
        when(scanService.getScan("owner@example.test", 42L)).thenReturn(scan("RUNNING", List.of(finding(1, "HIGH", "Header"))));
        AiAnalysisService service = new AiAnalysisService(scanService, repository, client, true, 10);

        AiAnalysisException error = assertThrows(AiAnalysisException.class,
                () -> service.analyze("owner@example.test", 42L));

        assertEquals("AI_SCAN_NOT_COMPLETED", error.getCode());
        verify(client, never()).analyze(anyList(), anyInt());
    }

    @Test
    void rejectsProviderCallsWhenTheFeatureIsDisabled() {
        when(scanService.getScan("owner@example.test", 42L)).thenReturn(scan("COMPLETED", List.of(finding(1, "HIGH", "Header"))));
        AiAnalysisService service = new AiAnalysisService(scanService, repository, client, false, 10);

        AiAnalysisException error = assertThrows(AiAnalysisException.class,
                () -> service.analyze("owner@example.test", 42L));

        assertEquals("AI_NOT_CONFIGURED", error.getCode());
        verify(client, never()).analyze(anyList(), anyInt());
    }

    @Test
    void rejectsAnEmptyCompletedScan() {
        when(scanService.getScan("owner@example.test", 42L)).thenReturn(scan("COMPLETED", List.of()));
        AiAnalysisService service = new AiAnalysisService(scanService, repository, client, true, 10);

        AiAnalysisException error = assertThrows(AiAnalysisException.class,
                () -> service.analyze("owner@example.test", 42L));

        assertEquals("AI_NO_FINDINGS", error.getCode());
        verify(client, never()).analyze(anyList(), anyInt());
    }

    private static ScanResponse scan(String status, List<FindingResponse> findings) {
        return new ScanResponse(42L, 3L, "internal.example.invalid", "https://internal.example.invalid", null,
                status, null, null, Instant.parse("2026-12-15T10:00:00Z"), Instant.parse("2026-12-15T10:01:00Z"),
                findings.size(), findings);
    }

    private static FindingResponse finding(long id, String severity, String title) {
        return new FindingResponse(id, "OWASP Top 10 2025 A05", "Description", 8.0, severity,
                "Configure safely", title, "High", "https://internal.example.invalid/path",
                "token", "sensitive evidence", "CWE-79", "WASC-15", "https://cwe.mitre.org/79", null);
    }
}
