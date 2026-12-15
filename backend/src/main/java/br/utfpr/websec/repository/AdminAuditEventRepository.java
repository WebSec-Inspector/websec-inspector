package br.utfpr.websec.repository;

import br.utfpr.websec.model.AdminAuditEvent;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;

import java.util.List;

public interface AdminAuditEventRepository extends JpaRepository<AdminAuditEvent, Long> {
    @Query("select event from AdminAuditEvent event order by event.createdAt desc, event.id desc")
    List<AdminAuditEvent> findLatest(Pageable pageable);
}
