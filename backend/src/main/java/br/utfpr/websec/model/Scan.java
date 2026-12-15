package br.utfpr.websec.model;

import jakarta.persistence.*;
import java.time.Instant;

@Entity
// Metadata edits must not overwrite a state changed concurrently by SQL/worker.
@org.hibernate.annotations.DynamicUpdate
@Table(name = "scans")
public class Scan {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @ManyToOne(optional = false)
    @JoinColumn(name = "domain_id")
    private Domain domain;

    /** Usuário autenticado que enviou a solicitação; nulo somente em linhas legadas. */
    @ManyToOne(fetch = FetchType.LAZY)
    @JoinColumn(name = "created_by_user_id")
    private User createdBy;

    @Column(length = 120)
    private String name;

    /** URL normalizada que o worker executa; nunca é reconstruída a partir do hostname. */
    @Column(name = "target_url", nullable = false, length = 2048)
    private String targetUrl;

    /** Texto exatamente como enviado pelo usuário, mantido para auditoria. */
    @Column(name = "submitted_url", length = 2048)
    private String submittedUrl;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false)
    private Status status = Status.PENDING_VERIFICATION;

    /** Código sanitizado persistido pelo worker quando uma tentativa falha. */
    @Column(name = "failure_code", length = 64)
    private String failureCode;

    /** Exclusão lógica para preservar findings e rastreabilidade. */
    @Column(name = "deleted_at")
    private Instant deletedAt;

    @Column(name = "created_at", nullable = false, updatable = false)
    private Instant createdAt = Instant.now();

    @Column(name = "started_at")
    private Instant startedAt;

    @Column(name = "finished_at")
    private Instant finishedAt;

    public enum Status {
        PENDING_VERIFICATION, // aguardando verificação de propriedade do domínio
        QUEUED,               // publicado na fila, aguardando worker
        RUNNING,               // worker executando OWASP ZAP
        COMPLETED,
        FAILED,
        CANCELLED             // cancelamento somente antes do enfileiramento
    }

    public Long getId() { return id; }
    public String getName() { return name; }
    public void setName(String name) { this.name = name; }
    public String getTargetUrl() { return targetUrl; }
    public void setTargetUrl(String targetUrl) { this.targetUrl = targetUrl; }
    public String getSubmittedUrl() { return submittedUrl; }
    public void setSubmittedUrl(String submittedUrl) { this.submittedUrl = submittedUrl; }
    public Instant getDeletedAt() { return deletedAt; }
    public void setDeletedAt(Instant deletedAt) { this.deletedAt = deletedAt; }
    public boolean isDeleted() { return deletedAt != null; }
    public Domain getDomain() { return domain; }
    public void setDomain(Domain domain) { this.domain = domain; }
    public User getCreatedBy() { return createdBy; }
    public void setCreatedBy(User createdBy) { this.createdBy = createdBy; }
    public Status getStatus() { return status; }
    public void setStatus(Status status) { this.status = status; }
    public String getFailureCode() { return failureCode; }
    public void setFailureCode(String failureCode) { this.failureCode = failureCode; }
    public Instant getCreatedAt() { return createdAt; }
    public Instant getStartedAt() { return startedAt; }
    public void setStartedAt(Instant startedAt) { this.startedAt = startedAt; }
    public Instant getFinishedAt() { return finishedAt; }
    public void setFinishedAt(Instant finishedAt) { this.finishedAt = finishedAt; }
}
