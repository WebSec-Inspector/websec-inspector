package br.utfpr.websec.service;

import br.utfpr.websec.dto.AdminUserResponse;
import br.utfpr.websec.dto.AdminAuditResponse;
import br.utfpr.websec.exception.ResourceNotFoundException;
import br.utfpr.websec.model.AdminAuditEvent;
import br.utfpr.websec.model.User;
import br.utfpr.websec.repository.AdminAuditEventRepository;
import br.utfpr.websec.repository.UserRepository;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

@Service
public class UserAdministrationService {

    private final UserRepository userRepository;
    private final AdminAuditEventRepository auditEventRepository;
    private final AccessControlService accessControlService;

    public UserAdministrationService(UserRepository userRepository,
                                     AdminAuditEventRepository auditEventRepository,
                                     AccessControlService accessControlService) {
        this.userRepository = userRepository;
        this.auditEventRepository = auditEventRepository;
        this.accessControlService = accessControlService;
    }

    @Transactional(readOnly = true)
    public List<AdminUserResponse> listUsers(String actorEmail) {
        User actor = getUserByEmail(actorEmail);
        accessControlService.requireAdministrator(actor);
        return userRepository.findAll(Sort.by(Sort.Direction.ASC, "name")).stream()
                .map(this::toResponse)
                .toList();
    }

    @Transactional(readOnly = true)
    public List<AdminAuditResponse> listAuditEvents(String actorEmail, int limit) {
        User actor = getUserByEmail(actorEmail);
        accessControlService.requireAdministrator(actor);
        if (limit < 1 || limit > 200) {
            throw new IllegalArgumentException("O limite de eventos deve estar entre 1 e 200");
        }
        return auditEventRepository.findLatest(PageRequest.of(0, limit))
                .stream()
                .map(AdminAuditResponse::from)
                .toList();
    }

    @Transactional
    public AdminUserResponse updateRole(String actorEmail, Long targetUserId, User.Role newRole) {
        if (newRole == null) {
            throw new IllegalArgumentException("O perfil é obrigatório");
        }
        User actor = getUserByEmail(actorEmail);
        accessControlService.requireAdministrator(actor);
        User target = getUserById(targetUserId);

        if (actor.getId().equals(target.getId()) && newRole != User.Role.ADMINISTRADOR) {
            throw new IllegalStateException("O administrador autenticado não pode remover o próprio perfil administrativo");
        }
        if (target.getRole() == User.Role.GERENTE
                && newRole != User.Role.GERENTE
                && userRepository.existsByManager_Id(target.getId())) {
            throw new IllegalStateException("Reatribua os clientes deste gerente antes de alterar seu perfil");
        }

        User.Role previousRole = target.getRole();
        Long previousManagerId = managerId(target);
        if (previousRole == newRole) {
            return toResponse(target);
        }

        if (newRole != User.Role.CLIENTE) {
            target.setManager(null);
        }
        target.setRole(newRole);
        User saved = userRepository.save(target);
        auditEventRepository.save(new AdminAuditEvent(actor, saved, AdminAuditEvent.Action.ROLE_CHANGED,
                previousRole, newRole, previousManagerId, managerId(saved)));
        return toResponse(saved);
    }

    @Transactional
    public AdminUserResponse assignManager(String actorEmail, Long clientId, Long managerId) {
        User actor = getUserByEmail(actorEmail);
        accessControlService.requireAdministrator(actor);
        User client = getUserById(clientId);

        if (client.getRole() != User.Role.CLIENTE) {
            throw new IllegalStateException("Somente usuários com perfil CLIENTE podem ser atribuídos a um gerente");
        }

        Long previousManagerId = managerId(client);

        if (managerId == null) {
            client.setManager(null);
        } else {
            User manager = getUserById(managerId);
            if (manager.getRole() != User.Role.GERENTE) {
                throw new IllegalArgumentException("O usuário informado não possui perfil GERENTE");
            }
            client.setManager(manager);
        }
        User saved = userRepository.save(client);
        Long newManagerId = managerId(saved);
        if (!java.util.Objects.equals(previousManagerId, newManagerId)) {
            auditEventRepository.save(new AdminAuditEvent(actor, saved, AdminAuditEvent.Action.MANAGER_ASSIGNED,
                    null, null, previousManagerId, newManagerId));
        }
        return toResponse(saved);
    }

    private User getUserByEmail(String email) {
        return userRepository.findByEmail(email)
                .orElseThrow(() -> new ResourceNotFoundException("Usuário autenticado não encontrado"));
    }

    private User getUserById(Long id) {
        return userRepository.findById(id)
                .orElseThrow(() -> new ResourceNotFoundException("Usuário não encontrado"));
    }

    private AdminUserResponse toResponse(User user) {
        return new AdminUserResponse(user.getId(), user.getName(), user.getEmail(), user.getRole(),
                managerId(user));
    }

    private Long managerId(User user) {
        return user.getManager() == null ? null : user.getManager().getId();
    }
}
