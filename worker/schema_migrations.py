"""Transactional PostgreSQL migrations shared by deployment and worker startup."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path


@dataclass(frozen=True)
class Migration:
    version: int
    checksum: str
    sql: str


def migration_manifest(directory=None):
    directory = Path(directory or Path(__file__).with_name('migrations'))
    result = []
    for path in sorted(directory.glob('[0-9][0-9][0-9]_*.sql')):
        content = path.read_text(encoding='utf-8').encode('utf-8')
        result.append(Migration(int(path.name[:3]), hashlib.sha256(content).hexdigest(), content.decode('utf-8')))
    if not result or [m.version for m in result] != list(range(1, len(result) + 1)):
        raise RuntimeError('Migration manifest must be a contiguous prefix starting at 1')
    return result


def validate_history(manifest, history):
    if len(history) > len(manifest) or any(v not in {m.version for m in manifest} for v, _ in history):
        raise RuntimeError('Database has newer or unknown migrations; incompatible application')
    if [v for v, _ in history] != [m.version for m in manifest[:len(history)]]:
        raise RuntimeError('Migration history contains a gap; expected a prefix')
    for migration, (_, checksum) in zip(manifest, history):
        if migration.checksum != checksum:
            raise RuntimeError(f'Migration checksum mismatch at version {migration.version}')


# Domain values each column must accept. A stale or extra CHECK (for example the
# historical Hibernate USER/ADMIN role check) keeps HTTP healthy while every
# write with a current value fails, so these are part of schema compatibility.
EXPECTED_CHECKS = {
    ('users', 'role'): {'CLIENTE', 'GERENTE', 'ADMINISTRADOR'},
    ('admin_audit_events', 'action'): {'ROLE_CHANGED', 'MANAGER_ASSIGNED'},
    ('admin_audit_events', 'previous_role'): {'CLIENTE', 'GERENTE', 'ADMINISTRADOR'},
    ('admin_audit_events', 'new_role'): {'CLIENTE', 'GERENTE', 'ADMINISTRADOR'},
    ('findings', 'severity'): {'LOW', 'MEDIUM', 'HIGH', 'CRITICAL', 'INFORMATIONAL'},
    ('scans', 'status'): {'PENDING_VERIFICATION', 'QUEUED', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED'},
    ('reports', 'status'): {'PENDING', 'GENERATING', 'READY', 'FAILED'},
    ('reports', 'email_status'): {'NOT_REQUESTED', 'PENDING', 'SENDING', 'SENT', 'FAILED'},
}


def check_values(column, definition):
    """Values of `column IN (...)` as PostgreSQL renders it, else None.

    PostgreSQL may cast the array to text[] or cast each literal to text
    after a dump and restore. Other expressions are not domain lists.
    """
    import re
    prefix = rf'CHECK \(\(\({re.escape(column)}\)::text = ANY '
    match = re.fullmatch(prefix + r'\(\(ARRAY\[(.*)\]\)::text\[\]\)\)\)', definition)
    literal = r"'([A-Z_]+)'::character varying"
    if not match:
        match = re.fullmatch(prefix + r'\(ARRAY\[(.*)\]\)\)\)', definition)
        literal = r"\('([A-Z_]+)'::character varying\)::text"
    if not match:
        return None
    items = match.group(1).split(', ')
    values = [re.fullmatch(literal, item) for item in items]
    if not all(values):
        return None
    result = [value.group(1) for value in values]
    return set(result) if len(set(result)) == len(result) else None


def validate_checks(cur):
    cur.execute('''SELECT t.relname,a.attname,cardinality(c.conkey),pg_get_constraintdef(c.oid),c.convalidated
        FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=ANY(c.conkey)
        WHERE n.nspname=current_schema() AND c.contype='c' ''')
    found = {}
    for table, column, columns, definition, validated in cur.fetchall():
        found.setdefault((table, column), []).append((columns, definition, validated))
    for (table, column), allowed in EXPECTED_CHECKS.items():
        checks = found.get((table, column), [])
        # Exactly one validated single-column CHECK with exactly the expected
        # domain. Missing admits invalid states; an extra, stale or multi-column
        # CHECK touching the column can reject valid writes.
        if (len(checks) != 1 or checks[0][0] != 1 or not checks[0][2]
                or check_values(column, checks[0][1]) != allowed):
            raise RuntimeError(f'Incompatible schema check: {table}.{column}')


LEGACY_COLUMNS = {
    'users': {'id', 'email', 'password_hash', 'name', 'role', 'created_at'},
    'domains': {'id', 'user_id', 'hostname', 'verification_token', 'verified_at'},
    'scans': {'id', 'domain_id', 'status', 'created_at', 'started_at', 'finished_at'},
    'findings': {'id', 'scan_id', 'owasp_category', 'description', 'cvss_score', 'severity', 'recommendation'},
    'reports': {'id', 'scan_id', 'pdf_url', 'sent_at'},
}


def validate_schema(cur):
    """Reject incompatible legacy structures before committing their adoption."""
    required = {
        'users': {'id': 'bigint', 'email': 'character varying', 'password_hash': 'character varying',
                  'name': 'character varying', 'role': 'character varying', 'manager_id': 'bigint', 'created_at': 'timestamp with time zone'},
        'domains': {'id': 'bigint', 'user_id': 'bigint', 'hostname': 'character varying',
                    'verification_token': 'character varying', 'verified_at': 'timestamp with time zone',
                    'is_active': 'boolean'},
        'scans': {'id': 'bigint', 'domain_id': 'bigint', 'name': 'character varying', 'status': 'character varying',
                  'created_at': 'timestamp with time zone', 'started_at': 'timestamp with time zone',
                  'finished_at': 'timestamp with time zone', 'deleted_at': 'timestamp with time zone'},
        'findings': {'id': 'bigint', 'scan_id': 'bigint', 'owasp_category': 'character varying',
                     'description': 'text', 'cvss_score': 'double precision', 'severity': 'character varying',
                     'recommendation': 'text', 'title': 'text', 'confidence': 'character varying',
                     'affected_url': 'text', 'affected_parameter': 'text', 'evidence': 'text',
                     'cwe_id': 'character varying', 'wasc_id': 'character varying',
                     'technical_reference': 'text', 'execution_timestamp': 'timestamp with time zone'},
        'reports': {'id': 'bigint', 'scan_id': 'bigint', 'pdf_url': 'character varying', 'sent_at': 'timestamp with time zone'},
    }
    not_null = {
        'users': {'id', 'email', 'password_hash', 'name', 'role', 'created_at'},
        'domains': {'id', 'user_id', 'hostname', 'verification_token'},
        'scans': {'id', 'domain_id', 'status', 'created_at'},
        'findings': {'id', 'scan_id', 'owasp_category', 'description', 'cvss_score', 'severity'},
        'reports': {'id', 'scan_id', 'pdf_url'},
    }
    required['reports'].update({'status':'character varying','generation_version':'integer',
        'attempt_count':'integer','worker_token':'uuid','lease_until':'timestamp with time zone',
        'generated_at':'timestamp with time zone','failure_code':'character varying'})
    not_null['reports'].update({'status','generation_version','attempt_count'})
    required['reports'].update({'email_status':'character varying','email_attempt_count':'integer',
        'email_worker_token':'uuid','email_lease_until':'timestamp with time zone','email_next_attempt_at':'timestamp with time zone',
        'email_failure_code':'character varying','email_recipient':'character varying'})
    not_null['reports'].update({'email_status','email_attempt_count'})
    required['findings'].update({'zap_rule_id':'character varying','http_method':'character varying'})
    for table in ('finding_cvss_assessments','finding_cvss_history'):
        required[table]={'id':'bigint','finding_id':'bigint','version':'character varying','vector':'character varying',
            'base_score':'double precision','severity':'character varying','justification':'text','assessed_by':'bigint',
            'assessed_at':'timestamp with time zone','revision':'bigint'}
        not_null[table]=set(required[table])
    not_null['domains'].add('is_active')
    required['scans'].update({'attempt_count':'integer','worker_token':'uuid',
        'lease_until':'timestamp with time zone','heartbeat_at':'timestamp with time zone',
        'next_attempt_at':'timestamp with time zone','failure_code':'character varying'})
    required['scans'].update({'target_url':'character varying','submitted_url':'character varying'})
    required['scans'].update({'created_by_user_id':'bigint'})
    not_null['scans'].update({'attempt_count','target_url'})
    required['verification_challenges']={'id':'uuid','user_id':'bigint','token':'character varying',
        'domain_id':'bigint','created_at':'timestamp with time zone'}
    not_null['verification_challenges']={'id','user_id','token','created_at'}
    required['report_email_deliveries']={'id':'bigint','report_id':'bigint','scan_id':'bigint',
        'generation_version':'integer','pdf_key':'character varying','attempt':'integer',
        'recipient':'character varying','status':'character varying','failure_code':'character varying',
        'attempted_at':'timestamp with time zone','finished_at':'timestamp with time zone'}
    not_null['report_email_deliveries']={'id','report_id','scan_id','generation_version','pdf_key',
        'attempt','recipient','status','attempted_at','finished_at'}
    required['refresh_families']={'id':'uuid','user_id':'bigint','created_at':'timestamp with time zone',
        'expires_at':'timestamp with time zone','revoked_at':'timestamp with time zone'}
    not_null['refresh_families']={'id','user_id','created_at','expires_at'}
    required['refresh_tokens']={'id':'uuid','family_id':'uuid','token_hash':'character varying',
        'created_at':'timestamp with time zone','consumed_at':'timestamp with time zone'}
    not_null['refresh_tokens']={'id','family_id','token_hash','created_at'}
    required['admin_audit_events']={'id':'bigint','actor_user_id':'bigint','target_user_id':'bigint',
        'action':'character varying','previous_role':'character varying','new_role':'character varying',
        'previous_manager_id':'bigint','new_manager_id':'bigint','created_at':'timestamp with time zone'}
    not_null['admin_audit_events']={'id','actor_user_id','target_user_id','action','created_at'}
    varchar_lengths={('scans','name'):120,('scans','failure_code'):64,
        ('scans','target_url'):2048,('scans','submitted_url'):2048,
        ('report_email_deliveries','status'):16,('report_email_deliveries','failure_code'):64,
        ('refresh_tokens','token_hash'):64,('admin_audit_events','action'):32,
        ('admin_audit_events','previous_role'):24,('admin_audit_events','new_role'):24}
    for table, columns in required.items():
        cur.execute('SELECT column_name,data_type,is_nullable,character_maximum_length,is_identity,column_default FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s', (table,))
        actual = {row[0]: row[1:] for row in cur.fetchall()}
        for column, kind in columns.items():
            if column not in actual or actual[column][0] != kind:
                raise RuntimeError(f'Incompatible schema type: {table}.{column}')
            if column in not_null[table] and actual[column][1] != 'NO':
                raise RuntimeError(f'Incompatible schema nullable column: {table}.{column}')
            expected_length = varchar_lengths.get((table, column), 255)
            if kind == 'character varying' and actual[column][2] != expected_length:
                raise RuntimeError(f'Incompatible schema length: {table}.{column}')
            if table == 'domains' and column == 'is_active' and actual[column][4] != 'true':
                raise RuntimeError('Incompatible schema default: domains.is_active must default to true')
        if columns['id']=='bigint' and actual['id'][3] != 'YES' and not (actual['id'][4] or '').startswith('nextval('):
            raise RuntimeError(f'Incompatible schema identity: {table}.id')
    cur.execute('''SELECT t.relname,c.contype,
        ARRAY(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY k(num,ord)
              JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.num ORDER BY k.ord),
        f.relname,
        ARRAY(SELECT a.attname::text FROM unnest(c.confkey) WITH ORDINALITY k(num,ord)
              JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.num ORDER BY k.ord)
        FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace LEFT JOIN pg_class f ON f.oid=c.confrelid
        WHERE n.nspname=current_schema()''')
    constraints = {(t, kind, tuple(cols), target, tuple(refcols)) for t, kind, cols, target, refcols in cur.fetchall()}
    needed = {(table, 'p', ('id',), None, ()) for table in required}
    needed |= {(table, 'u', cols, None, ()) for table, cols in [
        ('users', ('email',)), ('domains', ('verification_token',)),
        ('domains', ('hostname', 'user_id')), ('reports', ('scan_id',)),
        ('verification_challenges',('token',)),('verification_challenges',('domain_id',))]}
    needed |= {(table, 'f', (column,), target, ('id',)) for table, column, target in [
        ('users', 'manager_id', 'users'), ('domains', 'user_id', 'users'),
        ('scans', 'domain_id', 'domains'), ('findings', 'scan_id', 'scans'), ('reports', 'scan_id', 'scans'),
        ('verification_challenges','user_id','users'),('verification_challenges','domain_id','domains'),
        ('report_email_deliveries','report_id','reports'),
        ('scans','created_by_user_id','users'),
        ('admin_audit_events','actor_user_id','users'),('admin_audit_events','target_user_id','users'),
        ('admin_audit_events','previous_manager_id','users'),('admin_audit_events','new_manager_id','users')]}
    needed |= {(table,'f',(column,),target,('id',)) for table in ('finding_cvss_assessments','finding_cvss_history')
        for column,target in [('finding_id','findings'),('assessed_by','users')]}
    needed |= {('finding_cvss_assessments','u',('finding_id',),None,()),('finding_cvss_history','u',('finding_id','revision'),None,())}
    needed |= {('refresh_tokens','u',('token_hash',),None,()),
        ('refresh_tokens','f',('family_id',),'refresh_families',('id',)),
        ('refresh_families','f',('user_id',),'users',('id',))}
    if not needed.issubset(constraints):
        raise RuntimeError('Incompatible schema constraint: missing primary/unique/foreign key')
    validate_checks(cur)


def check_legacy(cur,tables,adopt_legacy):
    if not adopt_legacy:
        raise RuntimeError('Existing schema requires explicit adopt_legacy approval after backup')
    if tables != set(LEGACY_COLUMNS):
        raise RuntimeError('Unknown or partial legacy schema tables; inventory required')
    for table, required in LEGACY_COLUMNS.items():
        cur.execute('SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s',(table,))
        if not required.issubset({row[0] for row in cur.fetchall()}):
            raise RuntimeError(f'Unknown legacy schema columns in {table}')
    cur.execute("SELECT count(*) FROM users WHERE role IS NULL OR role NOT IN ('USER','ADMIN','CLIENTE','GERENTE','ADMINISTRADOR')")
    if cur.fetchone()[0]:
        raise RuntimeError('Unknown existing user role; inventory required')


def preflight(conn,*,adopt_legacy=False,directory=None):
    """Read-only approval/history gate, before stopping application writers.

    Pending SQL can still fail: this is not a replacement for a staging upgrade.
    """
    manifest=migration_manifest(directory)
    with conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            cur.execute("SET LOCAL statement_timeout='10s'")
            cur.execute('SELECT tablename FROM pg_tables WHERE schemaname=current_schema()')
            tables={row[0] for row in cur.fetchall()}
            if 'websec_schema_history' not in tables:
                if tables:check_legacy(cur,tables,adopt_legacy)
                return
            cur.execute('SELECT version,checksum FROM websec_schema_history ORDER BY version')
            history=cur.fetchall()
            validate_history(manifest,history)
            if len(history)==len(manifest):validate_schema(cur)


def migrate(conn, *, adopt_legacy=False, check_only=False, directory=None):
    manifest = migration_manifest(directory)
    applied = []
    # One transaction includes bootstrap, upgrades and history. No SQL file may
    # contain transaction-control statements; an error must roll back all files.
    with conn:
        with conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout = '10s'")
            cur.execute("SET LOCAL statement_timeout = '60s'")
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(current_database()), hashtext(current_schema()))")
            cur.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema()")
            tables = {row[0] for row in cur.fetchall()}
            if 'websec_schema_history' not in tables:
                if check_only:
                    raise RuntimeError('Schema migration required before application startup')
                if tables:
                    check_legacy(cur,tables,adopt_legacy)
                cur.execute('CREATE TABLE websec_schema_history (version integer PRIMARY KEY, checksum varchar(64) NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())')
            cur.execute('SELECT version,checksum FROM websec_schema_history ORDER BY version')
            history = cur.fetchall()
            validate_history(manifest, history)
            if check_only and len(history) != len(manifest):
                raise RuntimeError('Schema migration required before application startup')
            for migration in manifest[len(history):]:
                cur.execute(migration.sql)
                cur.execute('INSERT INTO websec_schema_history(version,checksum) VALUES (%s,%s)', (migration.version, migration.checksum))
                applied.append(migration.version)
            validate_schema(cur)
    return applied


def main():
    import argparse
    import psycopg2
    parser = argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--check', action='store_true')
    group.add_argument('--preflight', action='store_true')
    args = parser.parse_args()
    conn = psycopg2.connect(host=os.getenv('DB_HOST', 'localhost'), port=os.getenv('DB_PORT', '5432'),
                            dbname=os.getenv('DB_NAME', 'websec'), user=os.getenv('DB_USER', 'websec'),
                            password=os.getenv('DB_PASSWORD', 'websec'), connect_timeout=10)
    try:
        if args.preflight:
            preflight(conn,adopt_legacy=os.getenv('SCHEMA_ADOPT_LEGACY') == 'true')
            print('Schema preflight passed; no SQL migrations applied')
            return
        applied = migrate(conn, adopt_legacy=os.getenv('SCHEMA_ADOPT_LEGACY') == 'true', check_only=args.check)
        print('Schema compatible; applied versions:', applied)
    except Exception as exc:
        # PostgreSQL error detail can contain account data: never print it here.
        print('Schema migration/check failed:', type(exc).__name__)
        if isinstance(exc,RuntimeError):print(str(exc))
        raise SystemExit(1) from None
    finally:
        conn.close()


if __name__ == '__main__':
    main()
