package br.utfpr.websec.repository;

import br.utfpr.websec.model.ScanAiAnalysis;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Optional;

public interface ScanAiAnalysisRepository extends JpaRepository<ScanAiAnalysis, Long> {
    Optional<ScanAiAnalysis> findByScanIdAndPromptVersion(Long scanId, String promptVersion);
}
