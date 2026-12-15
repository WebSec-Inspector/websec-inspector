package br.utfpr.websec.dto;

import br.utfpr.websec.model.AdminAuditEvent;
import br.utfpr.websec.model.User;

import java.time.Instant;

public record AdminAuditResponse(
        Long id,
        Long actorUserId,
        Long targetUserId,
        AdminAuditEvent.Action action,
        User.Role previousRole,
        User.Role newRole,
        Long previousManagerId,
        Long newManagerId,
        Instant createdAt
) {
    public static AdminAuditResponse from(AdminAuditEvent event) {
        return new AdminAuditResponse(
                event.getId(), event.getActor().getId(), event.getTargetUser().getId(), event.getAction(),
                event.getPreviousRole(), event.getNewRole(), event.getPreviousManagerId(),
                event.getNewManagerId(), event.getCreatedAt());
    }
}
