"""Versioned migration contract; PostgreSQL tests use disposable schemas."""
import os
from pathlib import Path
import tempfile
import unittest
import uuid


class MigrationManifestTests(unittest.TestCase):
    def test_manifest_is_ordered_and_rejects_edited_history(self):
        from worker.schema_migrations import migration_manifest, validate_history
        manifest = migration_manifest()
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16], [item.version for item in manifest])
        validate_history(manifest, [(m.version, m.checksum) for m in manifest])
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            validate_history(manifest, [(1, "edited")])
        with self.assertRaisesRegex(RuntimeError, "newer|unknown"):
            validate_history(manifest, [(99, "unknown")])
        with self.assertRaisesRegex(RuntimeError, "gap|prefix"):
            validate_history(manifest, [(2, manifest[1].checksum)])

    def test_check_values_accepts_only_the_in_list_shape(self):
        from worker.schema_migrations import check_values
        definition = ("CHECK (((role)::text = ANY ((ARRAY['CLIENTE'::character varying, "
                      "'GERENTE'::character varying])::text[])))")
        self.assertEqual({'CLIENTE', 'GERENTE'}, check_values('role', definition))
        self.assertIsNone(check_values('severity', definition))
        self.assertIsNone(check_values('role', 'CHECK ((attempt_count >= 0))'))
        self.assertIsNone(check_values('role', definition.replace('= ANY', '<> ALL')))
        self.assertIsNone(check_values('role', definition.replace('(role)', '(lower((role)::text))')))
        self.assertIsNone(check_values('role', definition.replace("'GERENTE'", "'CLIENTE'")))

    def test_check_values_accepts_casts_from_restored_postgres_dump(self):
        from worker.schema_migrations import check_values
        definition = ("CHECK (((role)::text = ANY (ARRAY[('CLIENTE'::character varying)::text, "
                      "('GERENTE'::character varying)::text, ('ADMINISTRADOR'::character varying)::text])))")
        self.assertEqual({'CLIENTE', 'GERENTE', 'ADMINISTRADOR'}, check_values('role', definition))
        self.assertIsNone(check_values('role', definition.replace('= ANY', '<> ALL')))
        self.assertIsNone(check_values('role', definition.replace("'GERENTE'", "'CLIENTE'")))
        self.assertIsNone(check_values('role', definition.replace("('GERENTE'::character varying)::text",
                                                                  "upper('GERENTE'::text)")))


@unittest.skipUnless(os.getenv("TEST_POSTGRES_DSN"), "TEST_POSTGRES_DSN not configured")
class SchemaMigrationTests(unittest.TestCase):
    def setUp(self):
        import psycopg2
        from psycopg2 import sql
        self.conn = psycopg2.connect(os.environ["TEST_POSTGRES_DSN"])
        self.schema = "migration_" + uuid.uuid4().hex
        with self.conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
            cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(self.schema)))
        self.conn.commit()

    def tearDown(self):
        from psycopg2 import sql
        self.conn.rollback()
        with self.conn.cursor() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.conn.commit()
        self.conn.close()

    def migrate(self, **kwargs):
        from worker.schema_migrations import migrate
        return migrate(self.conn, **kwargs)

    def legacy(self, role="USER"):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute("DROP TABLE report_email_deliveries")
            cur.execute("DROP TABLE admin_audit_events")
            cur.execute("DROP TABLE refresh_tokens, refresh_families")
            cur.execute("DROP TABLE finding_cvss_history, finding_cvss_assessments")
            cur.execute("DROP TABLE verification_challenges")
            cur.execute("DROP TABLE websec_schema_history")
            cur.execute("ALTER TABLE domains DROP COLUMN IF EXISTS is_active")
            # Bancos legados não possuem as colunas de URL criadas pela migration 011.
            cur.execute("ALTER TABLE scans DROP COLUMN target_url, DROP COLUMN submitted_url")
            cur.execute("ALTER TABLE scans DROP COLUMN created_by_user_id")
            cur.execute("ALTER TABLE users DROP CONSTRAINT users_role_check")
            cur.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES ('legacy@example.invalid','same-hash','Legacy',%s,now())", (role,))
            cur.execute("ALTER TABLE findings DROP CONSTRAINT findings_severity_check")
            cur.execute("ALTER TABLE findings ADD CHECK (severity IN ('LOW','MEDIUM','HIGH','CRITICAL'))")
            cur.execute("INSERT INTO domains(user_id,hostname,verification_token) VALUES (1,'example.invalid','published-token')")
            cur.execute("INSERT INTO scans(domain_id,status,created_at) VALUES (1,'COMPLETED',now())")
            cur.execute("INSERT INTO findings(scan_id,owasp_category,description,cvss_score,severity) VALUES(1,'legacy','keep',3,'LOW')")
        self.conn.commit()

    def test_upgrade_from_domain_archival_preserves_existing_report_and_owner(self):
        import shutil
        migrations=Path(__file__).resolve().parents[1]/'migrations'
        with tempfile.TemporaryDirectory() as folder:
            for path in migrations.glob('*.sql'):
                if int(path.name[:3])<=7:shutil.copyfile(path,Path(folder)/path.name)
            # Build the historical release from its immutable SQL. The latest
            # runtime validator intentionally rejects a schema below version 8.
            from worker.schema_migrations import migration_manifest
            with self.conn.cursor() as cur:
                cur.execute("CREATE TABLE websec_schema_history(version integer PRIMARY KEY,checksum varchar(64) NOT NULL,applied_at timestamptz NOT NULL DEFAULT now())")
                for migration in migration_manifest(folder):
                    cur.execute(migration.sql)
                    cur.execute("INSERT INTO websec_schema_history(version,checksum) VALUES (%s,%s)",(migration.version,migration.checksum))
            self.conn.commit()
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES ('preserved@example.invalid','same-hash','Owner','CLIENTE',now())")
            cur.execute("INSERT INTO domains(user_id,hostname,verification_token,is_active) VALUES (1,'example.invalid','published-token',false)")
            cur.execute("INSERT INTO scans(domain_id,status,created_at) VALUES (1,'COMPLETED',now())")
            cur.execute("INSERT INTO reports(scan_id,pdf_url,sent_at) VALUES (1,'/data/reports/scan-1.pdf',now()) RETURNING id,scan_id,pdf_url,sent_at")
            original=cur.fetchone()
        self.conn.commit()
        self.assertEqual([8,9,10,11,12,13,14,15,16],self.migrate())
        with self.conn.cursor() as cur:
            cur.execute('SELECT id,scan_id,pdf_url,sent_at FROM reports')
            self.assertEqual(original,cur.fetchone())
            cur.execute('SELECT status,attempt_count FROM reports')
            self.assertEqual(('PENDING',0),cur.fetchone())
            cur.execute('SELECT is_active,verification_token FROM domains')
            self.assertEqual((False,'published-token'),cur.fetchone())
            cur.execute('SELECT created_by_user_id FROM scans')
            self.assertEqual((1,),cur.fetchone())
            cur.execute('SELECT password_hash FROM users')
            self.assertEqual(('same-hash',),cur.fetchone())

    def test_upgrade_from_finding_identity_preserves_report_email_state(self):
        import shutil
        migrations=Path(__file__).resolve().parents[1]/'migrations'
        with tempfile.TemporaryDirectory() as folder:
            for path in migrations.glob('*.sql'):
                if int(path.name[:3])<=10:shutil.copyfile(path,Path(folder)/path.name)
            # Historical release from its immutable SQL; the current validator
            # intentionally rejects a schema without the version 14 table.
            from worker.schema_migrations import migration_manifest
            with self.conn.cursor() as cur:
                cur.execute("CREATE TABLE websec_schema_history(version integer PRIMARY KEY,checksum varchar(64) NOT NULL,applied_at timestamptz NOT NULL DEFAULT now())")
                for migration in migration_manifest(folder):
                    cur.execute(migration.sql)
                    cur.execute("INSERT INTO websec_schema_history(version,checksum) VALUES (%s,%s)",(migration.version,migration.checksum))
            self.conn.commit()
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES ('owner@example.invalid','hash','Owner','CLIENTE',now())")
            cur.execute("INSERT INTO domains(user_id,hostname,verification_token) VALUES (1,'example.invalid','token')")
            cur.execute("INSERT INTO scans(domain_id,status,created_at) VALUES (1,'COMPLETED',now())")
            cur.execute("""INSERT INTO reports(scan_id,pdf_url,status,email_status,email_attempt_count,email_failure_code,sent_at)
                VALUES (1,'scan-1.pdf','READY','FAILED',3,'SMTP_UNAVAILABLE',NULL)""")
            cur.execute('SELECT * FROM reports')
            original=cur.fetchall()
        self.conn.commit()
        self.assertEqual([11,12,13,14,15,16],self.migrate())
        with self.conn.cursor() as cur:
            cur.execute('SELECT * FROM reports')
            self.assertEqual(original,cur.fetchall())
            cur.execute('SELECT count(*) FROM report_email_deliveries')
            self.assertEqual(0,cur.fetchone()[0])
            with self.assertRaises(Exception):
                cur.execute("""INSERT INTO report_email_deliveries(report_id,scan_id,generation_version,pdf_key,attempt,recipient,status,attempted_at)
                    VALUES (1,1,1,'scan-1.pdf',1,'owner@example.invalid','SENDING',now())""")
        self.conn.rollback()
        with self.conn.cursor() as cur:
            cur.execute("""INSERT INTO report_email_deliveries(report_id,scan_id,generation_version,pdf_key,attempt,recipient,status,attempted_at)
                VALUES (1,1,1,'scan-1.pdf',1,'owner@example.invalid','SENT',now())""")
            cur.execute('DELETE FROM reports')
            cur.execute('SELECT count(*) FROM report_email_deliveries')
            self.assertEqual(0,cur.fetchone()[0])
        self.conn.commit()

    def test_empty_database_bootstraps_and_repeat_is_noop(self):
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16], self.migrate())
        self.assertEqual([], self.migrate())
        with self.conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM websec_schema_history")
            self.assertEqual(16, cur.fetchone()[0])
            cur.execute("SELECT column_name,is_nullable FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='admin_audit_events'")
            self.assertEqual({('actor_user_id','NO'),('target_user_id','NO'),('action','NO'),('created_at','NO')},
                             {(row[0],row[1]) for row in cur.fetchall() if row[0] in {'actor_user_id','target_user_id','action','created_at'}})
            cur.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES ('new@example.invalid','hash','New','CLIENTE',now())")
            cur.execute("INSERT INTO domains(user_id,hostname,verification_token) VALUES (1,'new.example.invalid','new-token') RETURNING is_active")
            self.assertTrue(cur.fetchone()[0])

    def test_legacy_requires_explicit_adoption_and_preserves_data(self):
        self.legacy()
        with self.assertRaisesRegex(RuntimeError, "adopt"):
            self.migrate()
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16], self.migrate(adopt_legacy=True))
        with self.conn.cursor() as cur:
            cur.execute("SELECT password_hash,role FROM users")
            self.assertEqual([('same-hash', 'CLIENTE')], cur.fetchall())
            # O scan legado recebe o alvo inferido; o texto original nunca foi registrado.
            cur.execute("SELECT target_url,submitted_url FROM scans")
            self.assertEqual([('https://example.invalid', None)], cur.fetchall())
            cur.execute("SELECT verification_token FROM domains")
            self.assertEqual('published-token', cur.fetchone()[0])
            cur.execute("SELECT is_active FROM domains")
            self.assertTrue(cur.fetchone()[0])
            cur.execute("SELECT description FROM findings")
            self.assertEqual('keep', cur.fetchone()[0])
            cur.execute("INSERT INTO findings(scan_id,owasp_category,description,cvss_score,severity,evidence) VALUES (1,'new',%s,0,'INFORMATIONAL',%s)", ('d'*6001, 'e'*6001))
        self.conn.commit()

    def test_unknown_role_rolls_back_everything(self):
        self.legacy('UNKNOWN')
        with self.assertRaises(Exception):
            self.migrate(adopt_legacy=True)
        with self.conn.cursor() as cur:
            cur.execute("SELECT role FROM users")
            self.assertEqual('UNKNOWN', cur.fetchone()[0])
            cur.execute("SELECT to_regclass('websec_schema_history')")
            self.assertIsNone(cur.fetchone()[0])

    def test_partial_unknown_schema_is_not_adopted(self):
        with self.conn.cursor() as cur:
            cur.execute("CREATE TABLE users (id bigint PRIMARY KEY)")
        self.conn.commit()
        with self.assertRaisesRegex(RuntimeError, "schema|tables"):
            self.migrate(adopt_legacy=True)
        with self.conn.cursor() as cur:
            cur.execute("SELECT to_regclass('websec_schema_history')")
            self.assertIsNone(cur.fetchone()[0])

    def test_edited_sql_and_newer_database_block_startup(self):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute("UPDATE websec_schema_history SET checksum='changed' WHERE version=1")
        self.conn.commit()
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.migrate()

    def test_legacy_preflight_requires_approval_and_never_applies_sql(self):
        from worker.schema_migrations import preflight
        self.legacy()
        with self.assertRaisesRegex(RuntimeError,'adopt'):
            preflight(self.conn)
        preflight(self.conn,adopt_legacy=True)
        with self.conn.cursor() as cur:
            cur.execute("SELECT to_regclass('websec_schema_history'),to_regclass('verification_challenges')")
            self.assertEqual((None,None),cur.fetchone())
            cur.execute('SELECT role FROM users')
            self.assertEqual('USER',cur.fetchone()[0])

    def test_preflight_blocks_modified_history_without_mutating_it(self):
        from worker.schema_migrations import preflight
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute("UPDATE websec_schema_history SET checksum='changed' WHERE version=1")
        self.conn.commit()
        with self.assertRaisesRegex(RuntimeError,'checksum'):
            preflight(self.conn)

    def history(self):
        with self.conn.cursor() as cur:
            cur.execute('SELECT version,checksum,applied_at FROM websec_schema_history ORDER BY version')
            rows = cur.fetchall()
        self.conn.commit()  # preflight must start its own read-only transaction
        return rows

    def assert_check_blocks_every_gate(self, column):
        """Startup check, preflight and migrate all reject; nothing is written."""
        from worker.schema_migrations import preflight
        before = self.history()
        with self.assertRaisesRegex(RuntimeError, f'check: {column}'):
            self.migrate(check_only=True)
        self.conn.rollback()
        with self.assertRaisesRegex(RuntimeError, f'check: {column}'):
            preflight(self.conn)
        with self.assertRaisesRegex(RuntimeError, f'check: {column}'):
            self.migrate()
        self.assertEqual(before, self.history())

    def test_stale_role_check_blocks_startup_preflight_and_migration(self):
        # Incident class from #69: history is current, HTTP is healthy, but the
        # historical Hibernate check rejects every current role on registration.
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute('ALTER TABLE users DROP CONSTRAINT users_role_check')
            cur.execute("ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('USER','ADMIN'))")
        self.conn.commit()
        self.assert_check_blocks_every_gate('users.role')

    def test_extra_legacy_severity_check_alongside_current_one_is_rejected(self):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute("ALTER TABLE findings ADD CONSTRAINT findings_severity_legacy CHECK (severity IN ('LOW','MEDIUM','HIGH','CRITICAL'))")
        self.conn.commit()
        self.assert_check_blocks_every_gate('findings.severity')

    def test_inverted_role_check_with_same_literals_is_rejected(self):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute('ALTER TABLE users DROP CONSTRAINT users_role_check')
            cur.execute("ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role NOT IN ('CLIENTE','GERENTE','ADMINISTRADOR'))")
        self.conn.commit()
        self.assert_check_blocks_every_gate('users.role')

    def test_multi_column_check_on_domain_column_is_rejected(self):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute("ALTER TABLE users ADD CONSTRAINT users_legacy_role CHECK (role IN ('USER','ADMIN') AND id > 0)")
        self.conn.commit()
        self.assert_check_blocks_every_gate('users.role')

    def test_missing_or_unvalidated_status_check_is_rejected(self):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute('ALTER TABLE reports DROP CONSTRAINT reports_email_status_check')
        self.conn.commit()
        self.assert_check_blocks_every_gate('reports.email_status')
        with self.conn.cursor() as cur:
            cur.execute("ALTER TABLE reports ADD CONSTRAINT reports_email_status_check CHECK (email_status IN "
                        "('NOT_REQUESTED','PENDING','SENDING','SENT','FAILED')) NOT VALID")
        self.conn.commit()
        self.assert_check_blocks_every_gate('reports.email_status')

    def test_repeated_migration_on_populated_database_changes_nothing(self):
        self.migrate()
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES ('owner@example.invalid','hash','Owner','CLIENTE',now())")
            cur.execute("INSERT INTO domains(user_id,hostname,verification_token,verified_at) VALUES (1,'example.invalid','token',now())")
            cur.execute("INSERT INTO scans(domain_id,status,target_url,created_at,started_at,finished_at) VALUES (1,'COMPLETED','https://example.invalid',now(),now(),now())")
            cur.execute("INSERT INTO findings(scan_id,owasp_category,description,cvss_score,severity,evidence) VALUES (1,'A05','keep',5.5,'MEDIUM','e')")
            cur.execute("INSERT INTO reports(scan_id,pdf_url,status,email_status) VALUES (1,'scan-1.pdf','READY','SENT')")
        self.conn.commit()

        def snapshot():
            with self.conn.cursor() as cur:
                rows = {}
                for table in ('users', 'domains', 'scans', 'findings', 'reports', 'admin_audit_events', 'websec_schema_history'):
                    cur.execute(f'SELECT * FROM {table} ORDER BY 1')
                    rows[table] = cur.fetchall()
                cur.execute('''SELECT t.relname,c.conname,pg_get_constraintdef(c.oid),c.convalidated FROM pg_constraint c
                    JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
                    WHERE n.nspname=current_schema() ORDER BY 1,2''')
                rows['constraints'] = cur.fetchall()
                cur.execute('SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname=current_schema() ORDER BY 1,2')
                rows['indexes'] = cur.fetchall()
            self.conn.commit()
            return rows

        before = snapshot()
        self.assertEqual([], self.migrate())
        self.assertEqual(before, snapshot())
        # The history gate makes the call above a no-op; also prove the
        # repeatable domain migrations themselves leave populated data intact.
        from worker.schema_migrations import migration_manifest
        with self.conn.cursor() as cur:
            for migration in migration_manifest():
                if migration.version in (2, 3, 6):
                    cur.execute(migration.sql)
        self.conn.commit()
        self.assertEqual(before, snapshot())
        self.assertEqual([], self.migrate(check_only=True))

    def test_complete_legacy_with_wrong_type_or_missing_fk_is_rejected(self):
        self.legacy()
        with self.conn.cursor() as cur:
            cur.execute('ALTER TABLE users ALTER COLUMN name TYPE integer USING 1')
        self.conn.commit()
        with self.assertRaisesRegex(RuntimeError, 'type'):
            self.migrate(adopt_legacy=True)
        with self.conn.cursor() as cur:
            cur.execute("SELECT to_regclass('websec_schema_history')")
            self.assertIsNone(cur.fetchone()[0])
            cur.execute('ALTER TABLE users ALTER COLUMN name TYPE varchar(255) USING name::text')
            cur.execute('ALTER TABLE domains DROP CONSTRAINT domains_user_id_fkey')
        self.conn.commit()
        with self.assertRaisesRegex(RuntimeError, 'constraint'):
            self.migrate(adopt_legacy=True)
        with self.conn.cursor() as cur:
            cur.execute("SELECT to_regclass('websec_schema_history')")
            self.assertIsNone(cur.fetchone()[0])


if __name__ == '__main__':
    unittest.main()
