package br.utfpr.websec.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

@Component
public record ScanSubmissionLimits(
        @Value("${websec.scans.max-submissions-per-hour-per-owner:5}") int maxSubmissionsPerHourPerOwner,
        @Value("${websec.scans.max-active-per-owner:2}") int maxActivePerOwner,
        @Value("${websec.scans.max-submissions-per-hour-per-actor:20}") int maxSubmissionsPerHourPerActor,
        @Value("${websec.scans.max-active-per-actor:5}") int maxActivePerActor) {

    public ScanSubmissionLimits {
        if (maxSubmissionsPerHourPerOwner < 1 || maxActivePerOwner < 1
                || maxSubmissionsPerHourPerActor < 1 || maxActivePerActor < 1) {
            throw new IllegalArgumentException("Os limites de submissão de scans devem ser maiores que zero");
        }
    }
}
