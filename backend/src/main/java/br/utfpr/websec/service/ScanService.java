package br.utfpr.websec.service;

import br.utfpr.websec.dto.*;
import br.utfpr.websec.exception.DomainNotVerifiedException;
import br.utfpr.websec.exception.ResourceNotFoundException;
import br.utfpr.websec.exception.ScanStateChangedException;
import br.utfpr.websec.exception.ScanLimitExceededException;
import br.utfpr.websec.config.ScanSubmissionLimits;
import br.utfpr.websec.model.*;
import br.utfpr.websec.repository.*;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.time.Instant;
import java.time.Duration;
import java.util.List;
import java.util.UUID;

@Service
public class ScanService {
    private static final Logger log = LoggerFactory.getLogger(ScanService.class);

    private static final String QUEUE_KEY = "scan-queue";

    private final UserRepository userRepository;
    private final DomainRepository domainRepository;
    private final ScanRepository scanRepository;
    private final FindingRepository findingRepository;
    private final StringRedisTemplate redisTemplate;
    private final DomainVerificationService domainVerificationService;
    private final AccessControlService accessControlService;
    private final DevelopmentBypassService developmentBypassService;
    private final VerificationChallengeService verificationChallengeService;
    private final ScanSubmissionLimits submissionLimits;

    public ScanService(UserRepository userRepository,
                       DomainRepository domainRepository,
                       ScanRepository scanRepository,
                       FindingRepository findingRepository,
                       StringRedisTemplate redisTemplate,
                       DomainVerificationService domainVerificationService,
                       AccessControlService accessControlService,
                       DevelopmentBypassService developmentBypassService,
                       VerificationChallengeService verificationChallengeService,
                       ScanSubmissionLimits submissionLimits) {
        this.userRepository = userRepository;
        this.domainRepository = domainRepository;
        this.scanRepository = scanRepository;
        this.findingRepository = findingRepository;
        this.redisTemplate = redisTemplate;
        this.domainVerificationService = domainVerificationService;
        this.accessControlService = accessControlService;
        this.developmentBypassService = developmentBypassService;
        this.verificationChallengeService = verificationChallengeService;
        this.submissionLimits = submissionLimits;
    }

    /** Cria um scan para o próprio usuário ou para um cliente dentro do escopo do gerente/admin. */
    @Transactional
    public ScanResponse submitUrl(String userEmail, ScanRequest request) {
        User actor = getActor(userEmail);
        User owner = actor;
        if (request.targetUserId() != null) {
            owner = userRepository.findById(request.targetUserId())
                    .orElseThrow(() -> new ResourceNotFoundException("Usuário não encontrado"));
            accessControlService.requireResourceScope(actor, owner);
        }

        if(request.verificationChallengeId()!=null)
            verificationChallengeService.assertSelectable(request.verificationChallengeId(),actor,owner);
        ScanTarget target = ScanTarget.fromInput(request.url());
        final String hostname = target.hostname();
        List<Long> lockOrder = java.util.stream.Stream.of(actor.getId(), owner.getId())
                .distinct().sorted().toList();
        java.util.Map<Long, User> lockedUsers = new java.util.HashMap<>();
        for (Long userId : lockOrder) {
            User locked = userRepository.findByIdForDomainCreation(userId)
                    .orElseThrow(() -> new ResourceNotFoundException("Usuário não encontrado"));
            lockedUsers.put(locked.getId(), locked);
        }
        actor = lockedUsers.get(actor.getId());
        owner = lockedUsers.get(owner.getId());
        accessControlService.requireResourceScope(actor, owner);
        enforceSubmissionLimits(actor, owner);

        Domain domain = findOrCreateDomain(hostname, owner, request.verificationChallengeId());

        Scan scan = new Scan();
        scan.setDomain(domain);
        scan.setCreatedBy(actor);
        scan.setTargetUrl(target.targetUrl());
        scan.setSubmittedUrl(request.url());
        scan.setName(request.name() == null || request.name().isBlank() ? null : request.name().trim());
        scan.setStatus(Scan.Status.PENDING_VERIFICATION);
        scanRepository.save(scan);

        return toResponse(scan, List.of());
    }

    private void enforceSubmissionLimits(User actor, User owner) {
        Instant since = Instant.now().minus(Duration.ofHours(1));
        long submittedInWindow = scanRepository.countSubmissionsSince(owner.getId(), since);
        if (submittedInWindow >= submissionLimits.maxSubmissionsPerHourPerOwner()) {
            throw new ScanLimitExceededException("SCAN_OWNER_SUBMISSION_LIMIT",
                    "Limite de " + submissionLimits.maxSubmissionsPerHourPerOwner() +
                            " varreduras por hora atingido para esta conta.",
                    submissionLimits.maxSubmissionsPerHourPerOwner());
        }

        long active = scanRepository.countActiveForOwner(owner.getId(), List.of(
                Scan.Status.PENDING_VERIFICATION, Scan.Status.QUEUED, Scan.Status.RUNNING));
        if (active >= submissionLimits.maxActivePerOwner()) {
            throw new ScanLimitExceededException("SCAN_ACTIVE_LIMIT",
                    "Esta conta já possui " + submissionLimits.maxActivePerOwner() +
                            " varreduras pendentes ou em execução.",
                    submissionLimits.maxActivePerOwner());
        }

        if (!actor.getId().equals(owner.getId())) {
            long actorSubmissions = scanRepository.countSubmissionsCreatedBySince(actor.getId(), since);
            if (actorSubmissions >= submissionLimits.maxSubmissionsPerHourPerActor()) {
                throw new ScanLimitExceededException("SCAN_ACTOR_SUBMISSION_LIMIT",
                        "Limite de " + submissionLimits.maxSubmissionsPerHourPerActor() +
                                " solicitações gerenciadas por hora atingido.",
                        submissionLimits.maxSubmissionsPerHourPerActor());
            }

            long actorActive = scanRepository.countActiveCreatedBy(actor.getId(), List.of(
                    Scan.Status.PENDING_VERIFICATION, Scan.Status.QUEUED, Scan.Status.RUNNING));
            if (actorActive >= submissionLimits.maxActivePerActor()) {
                throw new ScanLimitExceededException("SCAN_ACTOR_ACTIVE_LIMIT",
                        "Este responsável já possui " + submissionLimits.maxActivePerActor() +
                                " solicitações pendentes ou em execução.",
                        submissionLimits.maxActivePerActor());
            }
        }
    }

    /** Serialize creation for an owner even when the domain row does not exist yet. */
    private Domain findOrCreateDomain(String hostname, User owner,UUID challengeId) {
        VerificationChallenge challenge=challengeId==null?null:verificationChallengeService.owned(challengeId,owner.getId());
        List<Domain> existing = domainRepository.findCanonicalDomains(hostname,owner.getId());
        if (existing.size() > 1) {
            throw new IllegalStateException("Existem domínios equivalentes com provas diferentes. É necessário revisar os registros antes de criar outra varredura.");
        }
        if (!existing.isEmpty()) {
            Domain domain = domainRepository.findByIdForUpdate(existing.get(0).getId()).orElse(existing.get(0));
            if (!domain.isActive()) throw new IllegalStateException("Este domínio está arquivado. Reative-o em Meus Domínios antes de iniciar uma varredura.");
            verificationChallengeService.bind(challenge,domain);
            return domain;
        }
        verificationChallengeService.assertUnbound(challenge);
        Domain domain = new Domain();
        domain.setUser(owner);
        domain.setHostname(hostname);
        domain.setVerificationToken(challenge==null?VerificationTokens.generate():challenge.getToken());
        domainRepository.save(domain);
        verificationChallengeService.bind(challenge,domain);
        return domain;
    }

    /** Confirma domínio e coloca na fila; o bypass só pode ser solicitado por administrador em dev. */
    @Transactional
    public ScanResponse confirmVerificationAndQueue(String userEmail, Long scanId, boolean bypass) {
        User actor = getActor(userEmail);
        Scan scan = findScanInScope(scanId, actor);

        if(bypass) developmentBypassService.requireEnabledFor(actor);
        if(scan.getStatus()!=Scan.Status.PENDING_VERIFICATION)return toResponse(scan,loadFindings(scanId));

        Domain domain = scan.getDomain();
        if (bypass) {
            // O bypass é por execução de desenvolvimento; não marca o domínio como comprovado.
        } else {
            boolean verified = domainVerificationService.isVerified(domain.getHostname(), domain.getVerificationToken());
            if (!verified) {
                ScanState state=readState(scanId);
                if(state.status()!=Scan.Status.PENDING_VERIFICATION)return toStateResponse(scan,state);
                throw new DomainNotVerifiedException(
                        "Ainda não encontramos o registro TXT ou a meta tag de verificação para \"" +
                                domain.getHostname() + "\". A propagação de DNS pode levar alguns minutos.");
            }
        }
        // A slow proof lookup holds no scan row lock. Only one pending transition
        // can win; never dirty the previously-read Scan entity afterwards.
        if(scanRepository.queuePending(scanId)==0)return toStateResponse(scan,readState(scanId));
        if(!bypass){domain.setVerifiedAt(Instant.now());domainRepository.save(domain);}
        enqueueAfterCommit(scan.getId());
        return toStateResponse(scan,new ScanState(Scan.Status.QUEUED,null,null,null));
    }

    @Transactional
    public ScanResponse cancelVerification(String userEmail,Long scanId){
        User actor=getActor(userEmail);Scan scan=findScanInScope(scanId,actor);
        if(scan.getStatus()==Scan.Status.CANCELLED)return toResponse(scan,List.of());
        if(scan.getStatus()!=Scan.Status.PENDING_VERIFICATION)throw new ScanStateChangedException(scan.getStatus());
        scanRepository.cancelPending(scanId);
        ScanState state=readState(scanId);
        if(state.status()!=Scan.Status.CANCELLED)throw new ScanStateChangedException(state.status());
        return toStateResponse(scan,state);
    }

    private ScanState readState(Long id){
        ScanState state=scanRepository.findState(id).orElseThrow(()->new ResourceNotFoundException("Scan não encontrado"));
        if(state.deletedAt()!=null)throw new ResourceNotFoundException("Scan não encontrado");
        return state;
    }

    private ScanResponse toStateResponse(Scan scan,ScanState state){
        Domain domain=scan.getDomain();List<FindingResponse> findings=loadFindings(scan.getId());
        return new ScanResponse(scan.getId(),domain.getId(),domain.getHostname(),scan.getTargetUrl(),scan.getName(),state.status().name(),state.failureCode(),
            state.status()==Scan.Status.PENDING_VERIFICATION?domain.getVerificationToken():null,
            scan.getCreatedAt(),state.finishedAt(),findings.size(),findings);
    }

    /** QUEUED no banco é o trabalho durável; Redis apenas acorda o worker. */
    private void enqueueAfterCommit(Long scanId) {
        Runnable enqueue = () -> {
            try {
                redisTemplate.opsForList().leftPush(QUEUE_KEY, scanId.toString());
            } catch (org.springframework.dao.DataAccessException ex) {
                log.warn("Scan {} permanece QUEUED; notificação Redis indisponível", scanId);
            }
        };
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    enqueue.run();
                }
            });
        } else {
            enqueue.run();
        }
    }

    @Transactional(readOnly = true)
    public ScanResponse getScan(String userEmail, Long scanId) {
        User actor = getActor(userEmail);
        Scan scan = findScanInScope(scanId, actor);
        return toResponse(scan, loadFindings(scanId));
    }

    @Transactional(readOnly = true)
    public List<ScanResponse> history(String userEmail, Long domainId) {
        User actor = getActor(userEmail);
        Domain domain = domainRepository.findById(domainId)
                .orElseThrow(() -> new ResourceNotFoundException("Domínio não encontrado"));
        accessControlService.requireResourceScope(actor, domain.getUser());
        return scanRepository.findByDomainIdAndDeletedAtIsNullOrderByCreatedAtDesc(domainId).stream()
                .map(scan -> toResponse(scan, loadFindings(scan.getId())))
                .toList();
    }

    /** Atualiza somente metadados; o estado é controlado pelo fluxo de processamento. */
    @Transactional
    public ScanResponse updateScan(String userEmail, Long scanId, UpdateScanRequest request) {
        User actor = getActor(userEmail);
        accessControlService.requireManagerOrAdministrator(actor);
        Scan scan = findScanInScope(scanId, actor);
        scan.setName(request.name().trim());
        scanRepository.save(scan);
        return toResponse(scan, loadFindings(scanId));
    }

    /** Exclusão lógica; scans na fila ou em execução não podem ser removidos do fluxo. */
    @Transactional
    public void deleteScan(String userEmail, Long scanId) {
        User actor = getActor(userEmail);
        accessControlService.requireManagerOrAdministrator(actor);
        Scan scan = findScanInScope(scanId, actor);
        if (scan.getStatus() == Scan.Status.QUEUED || scan.getStatus() == Scan.Status.RUNNING) {
            throw new IllegalStateException("Não é possível excluir um scan enfileirado ou em execução");
        }
        scan.setDeletedAt(Instant.now());
        scanRepository.save(scan);
    }

    private User getActor(String email) {
        return userRepository.findByEmail(email)
                .orElseThrow(() -> new ResourceNotFoundException("Usuário não encontrado"));
    }

    private Scan findScanInScope(Long scanId, User actor) {
        Scan scan = scanRepository.findById(scanId)
                .orElseThrow(() -> new ResourceNotFoundException("Scan não encontrado"));
        if (scan.isDeleted()) {
            throw new ResourceNotFoundException("Scan não encontrado");
        }
        accessControlService.requireResourceScope(actor, scan.getDomain().getUser());
        return scan;
    }

    private List<FindingResponse> loadFindings(Long scanId) {
        return findingRepository.findByScanId(scanId).stream()
                .map(f -> new FindingResponse(f.getId(), f.getOwaspCategory(), f.getDescription(),
                        f.getCvssScore(), f.getSeverity().name(), f.getRecommendation(),
                        f.getTitle() == null ? f.getOwaspCategory() : f.getTitle(), f.getConfidence(),
                        f.getAffectedUrl(), f.getAffectedParameter(), f.getEvidence(), f.getCweId(),
                        f.getWascId(), f.getTechnicalReference(), f.getExecutionTimestamp()))
                .toList();
    }

    /** RF — domínios do usuário autenticado, origem do domainId no frontend. */
    public List<DomainResponse> listDomains(String userEmail) {
        User user = userRepository.findByEmail(userEmail)
                .orElseThrow(() -> new IllegalStateException("Usuário não encontrado"));
        return domainRepository.findByUserIdOrderByHostnameAsc(user.getId()).stream()
                .filter(Domain::isActive)
                .map(d -> new DomainResponse(d.getId(), d.getHostname(), d.isVerified(), d.getVerifiedAt(), d.isActive()))
                .toList();
    }

    private ScanResponse toResponse(Scan scan, List<FindingResponse> findings) {
        Domain domain = scan.getDomain();
        return new ScanResponse(
                scan.getId(),
                domain.getId(),
                domain.getHostname(),
                scan.getTargetUrl(),
                scan.getName(),
                scan.getStatus().name(),
                scan.getFailureCode(),
                scan.getStatus() == Scan.Status.PENDING_VERIFICATION ? domain.getVerificationToken() : null,
                scan.getCreatedAt(),
                scan.getFinishedAt(),
                findings.size(),
                findings
        );
    }

}
