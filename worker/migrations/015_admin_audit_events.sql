-- Persistent record of administrative role and manager assignments.
CREATE TABLE admin_audit_events (
    id bigserial PRIMARY KEY,
    actor_user_id bigint NOT NULL REFERENCES users(id),
    target_user_id bigint NOT NULL REFERENCES users(id),
    action varchar(32) NOT NULL CHECK (action IN ('ROLE_CHANGED','MANAGER_ASSIGNED')),
    previous_role varchar(24) CHECK (previous_role IN ('CLIENTE','GERENTE','ADMINISTRADOR')),
    new_role varchar(24) CHECK (new_role IN ('CLIENTE','GERENTE','ADMINISTRADOR')),
    previous_manager_id bigint REFERENCES users(id),
    new_manager_id bigint REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX admin_audit_events_created_at_idx ON admin_audit_events(created_at DESC, id DESC);
