package br.utfpr.websec.model;

import jakarta.persistence.*;
import java.time.Instant;

@Entity
@Table(name = "admin_audit_events")
public class AdminAuditEvent {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "actor_user_id", nullable = false, updatable = false)
    private User actor;

    @ManyToOne(fetch = FetchType.LAZY, optional = false)
    @JoinColumn(name = "target_user_id", nullable = false, updatable = false)
    private User targetUser;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 32, updatable = false)
    private Action action;

    @Enumerated(EnumType.STRING)
    @Column(name = "previous_role", length = 24, updatable = false)
    private User.Role previousRole;

    @Enumerated(EnumType.STRING)
    @Column(name = "new_role", length = 24, updatable = false)
    private User.Role newRole;

    @Column(name = "previous_manager_id", updatable = false)
    private Long previousManagerId;

    @Column(name = "new_manager_id", updatable = false)
    private Long newManagerId;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt = Instant.now();

    protected AdminAuditEvent() {}

    public AdminAuditEvent(User actor, User targetUser, Action action,
                           User.Role previousRole, User.Role newRole,
                           Long previousManagerId, Long newManagerId) {
        this.actor = actor;
        this.targetUser = targetUser;
        this.action = action;
        this.previousRole = previousRole;
        this.newRole = newRole;
        this.previousManagerId = previousManagerId;
        this.newManagerId = newManagerId;
    }

    public enum Action { ROLE_CHANGED, MANAGER_ASSIGNED }

    public Long getId() { return id; }
    public User getActor() { return actor; }
    public User getTargetUser() { return targetUser; }
    public Action getAction() { return action; }
    public User.Role getPreviousRole() { return previousRole; }
    public User.Role getNewRole() { return newRole; }
    public Long getPreviousManagerId() { return previousManagerId; }
    public Long getNewManagerId() { return newManagerId; }
    public Instant getCreatedAt() { return createdAt; }
}
