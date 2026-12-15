package br.utfpr.websec.service;

import br.utfpr.websec.dto.AdminUserResponse;
import br.utfpr.websec.model.AdminAuditEvent;
import br.utfpr.websec.model.User;
import br.utfpr.websec.repository.AdminAuditEventRepository;
import br.utfpr.websec.repository.UserRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.data.domain.Pageable;

import java.util.Optional;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class UserAdministrationServiceTest {

    private UserRepository users;
    private AdminAuditEventRepository auditEvents;
    private UserAdministrationService service;
    private User admin;
    private User manager;
    private User client;

    @BeforeEach
    void setUp() {
        users = mock(UserRepository.class);
        auditEvents = mock(AdminAuditEventRepository.class);
        service = new UserAdministrationService(users, auditEvents, new AccessControlService());
        admin = user(1L, User.Role.ADMINISTRADOR);
        manager = user(2L, User.Role.GERENTE);
        client = user(3L, User.Role.CLIENTE);
        when(users.findByEmail(admin.getEmail())).thenReturn(Optional.of(admin));
        when(users.findByEmail(client.getEmail())).thenReturn(Optional.of(client));
        when(users.findById(1L)).thenReturn(Optional.of(admin));
        when(users.findById(2L)).thenReturn(Optional.of(manager));
        when(users.findById(3L)).thenReturn(Optional.of(client));
        when(users.save(any(User.class))).thenAnswer(invocation -> invocation.getArgument(0));
    }

    @Test
    void apenasAdministradorPodeAlterarPerfil() {
        assertThrows(AccessDeniedException.class,
                () -> service.updateRole(client.getEmail(), manager.getId(), User.Role.GERENTE));
    }

    @Test
    void administradorPodeAtribuirGerenteAoCliente() {
        AdminUserResponse response = service.assignManager(admin.getEmail(), client.getId(), manager.getId());
        assertEquals(User.Role.CLIENTE, response.role());
        assertEquals(manager.getId(), response.managerId());
        assertSame(manager, client.getManager());
        verify(auditEvents).save(argThat(event ->
                event.getAction() == AdminAuditEvent.Action.MANAGER_ASSIGNED
                        && event.getActor() == admin
                        && event.getTargetUser() == client
                        && event.getPreviousManagerId() == null
                        && manager.getId().equals(event.getNewManagerId())));
    }

    @Test
    void administradorNaoPodeAtribuirUsuarioQueNaoSejaGerente() {
        assertThrows(IllegalArgumentException.class,
                () -> service.assignManager(admin.getEmail(), client.getId(), admin.getId()));
        assertNull(client.getManager());
        verifyNoInteractions(auditEvents);
    }

    @Test
    void alteracaoDePapelRegistraEstadoAnteriorENovoNaMesmaTransacao() {
        AdminUserResponse response = service.updateRole(admin.getEmail(), client.getId(), User.Role.GERENTE);

        assertEquals(User.Role.GERENTE, response.role());
        verify(auditEvents).save(argThat(event ->
                event.getAction() == AdminAuditEvent.Action.ROLE_CHANGED
                        && event.getActor() == admin
                        && event.getTargetUser() == client
                        && event.getPreviousRole() == User.Role.CLIENTE
                        && event.getNewRole() == User.Role.GERENTE));
    }

    @Test
    void operacoesSemMudancaNaoCriamEventosDeAuditoria() {
        service.updateRole(admin.getEmail(), client.getId(), User.Role.CLIENTE);
        service.assignManager(admin.getEmail(), client.getId(), null);

        verifyNoInteractions(auditEvents);
    }

    @Test
    void apenasAdministradorPodeConsultarAuditoriaEConsultaTemLimite() {
        when(auditEvents.findLatest(any(Pageable.class))).thenReturn(java.util.List.of());

        assertTrue(service.listAuditEvents(admin.getEmail(), 50).isEmpty());
        verify(auditEvents).findLatest(argThat(pageable -> pageable.getPageSize() == 50));
        assertThrows(AccessDeniedException.class, () -> service.listAuditEvents(client.getEmail(), 50));
        assertThrows(IllegalArgumentException.class, () -> service.listAuditEvents(admin.getEmail(), 201));
    }

    private static User user(Long id, User.Role role) {
        User user = new User();
        ReflectionTestUtils.setField(user, "id", id);
        user.setRole(role);
        user.setEmail("user" + id + "@example.test");
        user.setName("User " + id);
        return user;
    }
}
