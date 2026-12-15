package br.utfpr.websec.controller;

import br.utfpr.websec.dto.AdminAuditResponse;
import br.utfpr.websec.service.UserAdministrationService;
import io.swagger.v3.oas.annotations.tags.Tag;
import org.springframework.http.ResponseEntity;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/admin/audit")
@PreAuthorize("hasRole('ADMINISTRADOR')")
@Tag(name = "Auditoria Administrativa")
public class AdminAuditController {

    private final UserAdministrationService userAdministrationService;

    public AdminAuditController(UserAdministrationService userAdministrationService) {
        this.userAdministrationService = userAdministrationService;
    }

    @GetMapping
    public ResponseEntity<List<AdminAuditResponse>> list(
            Authentication auth,
            @RequestParam(defaultValue = "50") int limit) {
        return ResponseEntity.ok(userAdministrationService.listAuditEvents(auth.getName(), limit));
    }
}
