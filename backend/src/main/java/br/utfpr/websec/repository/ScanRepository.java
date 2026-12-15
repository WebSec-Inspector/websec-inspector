package br.utfpr.websec.repository;

import br.utfpr.websec.model.Scan;
import org.springframework.data.jpa.repository.JpaRepository;
import java.util.List;
import java.util.Optional;
import br.utfpr.websec.dto.ScanState;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.repository.query.Param;
import java.time.Instant;

public interface ScanRepository extends JpaRepository<Scan, Long> {
    @Modifying
    @Query(value="UPDATE scans SET status='QUEUED' WHERE id=:id AND status='PENDING_VERIFICATION' AND deleted_at IS NULL",nativeQuery=true)
    int queuePending(@Param("id") Long id);

    @Modifying
    @Query(value="UPDATE scans SET status='CANCELLED',finished_at=now() WHERE id=:id AND status='PENDING_VERIFICATION' AND deleted_at IS NULL",nativeQuery=true)
    int cancelPending(@Param("id") Long id);

    @Query("select new br.utfpr.websec.dto.ScanState(s.status,s.failureCode,s.finishedAt,s.deletedAt) from Scan s where s.id=:id")
    Optional<ScanState> findState(@Param("id") Long id);

    List<Scan> findByDomainIdAndDeletedAtIsNullOrderByCreatedAtDesc(Long domainId);

    boolean existsByDomainIdAndDeletedAtIsNullAndStatusIn(Long domainId, List<Scan.Status> statuses);

    @Query("select count(s) from Scan s where s.domain.user.id = :ownerId and s.createdAt >= :since")
    long countSubmissionsSince(@Param("ownerId") Long ownerId, @Param("since") Instant since);

    @Query("select count(s) from Scan s where s.createdBy.id = :actorId and s.createdAt >= :since")
    long countSubmissionsCreatedBySince(@Param("actorId") Long actorId, @Param("since") Instant since);

    @Query("select count(s) from Scan s where s.domain.user.id = :ownerId " +
            "and s.deletedAt is null and s.status in :statuses")
    long countActiveForOwner(@Param("ownerId") Long ownerId, @Param("statuses") List<Scan.Status> statuses);

    @Query("select count(s) from Scan s where s.createdBy.id = :actorId " +
            "and s.deletedAt is null and s.status in :statuses")
    long countActiveCreatedBy(@Param("actorId") Long actorId, @Param("statuses") List<Scan.Status> statuses);
}
