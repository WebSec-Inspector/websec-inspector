"""Durable owner-addressed delivery. SMTP acceptance is not an inbox receipt."""
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import uuid

try:
    from .email_service import enabled, send_pdf, DeliveryError, config_errors
except ImportError:
    from email_service import enabled, send_pdf, DeliveryError, config_errors

log = logging.getLogger(__name__)
_config_logged = False


@dataclass(frozen=True)
class EmailClaim:
    report_id: int
    scan_id: int
    version: int
    file_key: str
    recipient: str
    token: str
    attempt: int
    attempted_at: object = None


def smtp_ready():
    """Misconfiguration is operational, not a report failure: keep PENDING."""
    global _config_logged
    errors = config_errors()
    if errors and not _config_logged:
        log.error('Envio de relatórios por e-mail pausado; configuração SMTP inválida: %s', '; '.join(errors))
    elif not errors and _config_logged:
        log.info('Configuração SMTP válida; envio de relatórios por e-mail retomado')
    _config_logged = bool(errors)
    return not errors


def claim_email(conn):
    if not enabled():
        return None
    ready = smtp_ready()
    with conn:
        with conn.cursor() as cur:
            # A third attempt lost to a crash never reached finish_email: close it
            # and record it in the history, timed from its claim (lease - 10 min).
            cur.execute("""UPDATE reports r SET email_status='FAILED',email_failure_code='EMAIL_ATTEMPTS_EXHAUSTED',
                email_worker_token=NULL,email_lease_until=NULL
                FROM (SELECT id,email_lease_until FROM reports WHERE email_attempt_count>=3
                      AND email_status='SENDING' AND email_lease_until<now() FOR UPDATE SKIP LOCKED) old
                WHERE r.id=old.id
                RETURNING r.id,r.scan_id,r.generation_version,r.pdf_url,r.email_attempt_count,
                    COALESCE(r.email_recipient,''),old.email_lease_until-interval '10 minutes'""")
            for swept in cur.fetchall():
                cur.execute("""INSERT INTO report_email_deliveries(report_id,scan_id,generation_version,pdf_key,
                    attempt,recipient,status,failure_code,attempted_at)
                    VALUES (%s,%s,%s,%s,%s,%s,'FAILED','EMAIL_ATTEMPTS_EXHAUSTED',%s)""",swept)
            cur.execute("""UPDATE reports SET email_status='FAILED',email_failure_code='EMAIL_ATTEMPTS_EXHAUSTED',
                email_worker_token=NULL,email_lease_until=NULL WHERE email_attempt_count>=3 AND email_status='PENDING'""")
            if not ready:
                # Without a usable transport, an orphaned lease goes back to
                # PENDING without counting an attempt, so the PDF is not stuck in
                # SENDING (report regeneration refuses SENDING).
                cur.execute("""UPDATE reports SET email_status='PENDING',email_worker_token=NULL,email_lease_until=NULL
                    WHERE id IN (SELECT id FROM reports WHERE email_status='SENDING' AND email_lease_until<now()
                                 AND email_attempt_count<3 FOR UPDATE SKIP LOCKED)""")
                return None
            cur.execute("""SELECT r.id,r.scan_id,r.generation_version,r.pdf_url,u.email,r.email_attempt_count
                FROM reports r JOIN scans s ON s.id=r.scan_id JOIN domains d ON d.id=s.domain_id JOIN users u ON u.id=d.user_id
                WHERE r.status='READY' AND s.status='COMPLETED' AND s.deleted_at IS NULL AND r.email_attempt_count<3
                AND ((r.email_status='PENDING' AND (r.email_next_attempt_at IS NULL OR r.email_next_attempt_at<=now()))
                    OR (r.email_status='SENDING' AND r.email_lease_until<now()))
                ORDER BY r.id FOR UPDATE OF r SKIP LOCKED LIMIT 1""")
            row = cur.fetchone()
            if row is None:
                return None
            token = str(uuid.uuid4())
            cur.execute("""UPDATE reports SET email_status='SENDING',email_worker_token=%s,
                email_lease_until=now()+interval '10 minutes',email_attempt_count=email_attempt_count+1,
                email_recipient=%s,email_failure_code=NULL,email_next_attempt_at=NULL WHERE id=%s
                RETURNING now()""",(token,row[4],row[0]))
            return EmailClaim(*row[:5],token,row[5]+1,cur.fetchone()[0])


def finish_email(conn, claim, error=None):
    retry = error is not None and error.retryable and claim.attempt < 3
    status = 'SENT' if error is None else 'PENDING' if retry else 'FAILED'
    with conn:
        with conn.cursor() as cur:
            cur.execute("""UPDATE reports SET email_status=%s,
                sent_at=CASE WHEN %s='SENT' THEN now() ELSE sent_at END,
                email_failure_code=%s,email_worker_token=NULL,email_lease_until=NULL,
                email_next_attempt_at=CASE WHEN %s THEN now()+(%s*interval '1 second') ELSE NULL END
                WHERE id=%s AND email_worker_token=%s AND email_status='SENDING' AND email_lease_until>now()
                AND pdf_url=%s AND status='READY'
                RETURNING id""",(status,status,error.code if error else None,retry,60*claim.attempt,
                                   claim.report_id,claim.token,claim.file_key))
            if cur.fetchone() is None:
                return False
            # Audit only the attempt that still owned the lease. Codes are our
            # sanitized vocabulary: no SMTP reply text, host or credential.
            cur.execute("""INSERT INTO report_email_deliveries(report_id,scan_id,generation_version,pdf_key,
                attempt,recipient,status,failure_code,attempted_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,COALESCE(%s,now()))""",
                (claim.report_id,claim.scan_id,claim.version,claim.file_key,claim.attempt,claim.recipient,
                 'RETRY' if retry else status,error.code if error else None,claim.attempted_at))
            return True


def process_next_email(conn):
    claim = claim_email(conn)
    if claim is None:
        return False
    try:
        # Keep scan visibility and this PDF attempt locked through the bounded SMTP
        # exchange. Soft-delete waits; another worker skips the locked report.
        with conn:
            with conn.cursor() as cur:
                cur.execute("""SELECT 1 FROM reports r JOIN scans s ON s.id=r.scan_id
                    WHERE r.id=%s AND r.email_worker_token=%s AND r.email_status='SENDING'
                    AND r.email_lease_until>now() AND s.deleted_at IS NULL AND s.status='COMPLETED'
                    AND r.status='READY' AND r.pdf_url=%s FOR SHARE OF s FOR UPDATE OF r""",(claim.report_id,claim.token,claim.file_key))
                if cur.fetchone() is None:
                    raise DeliveryError('REPORT_UNAVAILABLE')
            root = Path(os.getenv('REPORTS_DIR','/data/reports')).resolve()
            key = claim.file_key
            if not key or '/' in key or '\\' in key or Path(key).name != key or not key.endswith('.pdf'):
                raise DeliveryError('ATTACHMENT_INVALID')
            file = root/key
            if file.is_symlink() or file.resolve().parent != root:
                raise DeliveryError('ATTACHMENT_INVALID')
            send_pdf(claim.report_id,claim.scan_id,claim.version,file,claim.recipient)
    except DeliveryError as error:
        finish_email(conn,claim,error)
        log.warning('Report %s email attempt %s: %s',claim.report_id,claim.attempt,error.code)
    except Exception:
        conn.rollback()
        finish_email(conn,claim,DeliveryError('EMAIL_INTERNAL_ERROR',retryable=True))
        log.warning('Report %s email attempt %s failed',claim.report_id,claim.attempt)
    else:
        finish_email(conn,claim)
    return True
