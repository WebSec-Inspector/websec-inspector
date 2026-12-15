package br.utfpr.websec.controller;

import br.utfpr.websec.dto.AiAnalysisResponse;
import br.utfpr.websec.dto.AiCapabilityResponse;
import br.utfpr.websec.service.AiAnalysisService;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api")
@Tag(name = "Análise assistida por IA")
public class AiAnalysisController {
    private final AiAnalysisService aiAnalysisService;

    public AiAnalysisController(AiAnalysisService aiAnalysisService) {
        this.aiAnalysisService = aiAnalysisService;
    }

    @GetMapping("/ai/capability")
    public ResponseEntity<AiCapabilityResponse> capability() {
        return ResponseEntity.ok(aiAnalysisService.capability());
    }

    @PostMapping("/scans/{scanId}/ai-analysis")
    public ResponseEntity<AiAnalysisResponse> analyze(Authentication auth, @PathVariable Long scanId) {
        return ResponseEntity.ok(aiAnalysisService.analyze(auth.getName(), scanId));
    }
}
