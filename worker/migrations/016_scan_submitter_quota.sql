-- Keep the authenticated creator so manager and administrator submissions can
-- be counted independently from the target account's own quota.
ALTER TABLE scans ADD COLUMN created_by_user_id bigint REFERENCES users(id);
UPDATE scans s SET created_by_user_id = d.user_id
FROM domains d WHERE d.id = s.domain_id AND s.created_by_user_id IS NULL;
CREATE INDEX scans_created_by_created_at_idx ON scans(created_by_user_id, created_at);
