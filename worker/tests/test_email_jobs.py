import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_scan_jobs

# Valid transport configuration; send_pdf itself is replaced in these tests.
SMTP={'SMTP_HOST':'localhost','SMTP_PORT':'1025','SMTP_TLS_MODE':'none','SMTP_USER':'',
      'SMTP_PASSWORD':'','SMTP_PASSWORD_FILE':'','SMTP_TIMEOUT_SECONDS':'15',
      'REPORT_FROM_EMAIL':'reports@example.invalid'}


@unittest.skipUnless(os.getenv('TEST_POSTGRES_DSN'),'TEST_POSTGRES_DSN not configured')
class EmailJobsTests(unittest.TestCase):
    setUp=test_scan_jobs.ScanJobTests.setUp
    tearDown=test_scan_jobs.ScanJobTests.tearDown

    def ready(self):
        from worker.scan_jobs import claim_next,complete
        from worker.report_jobs import process_next_report
        complete(self.conn,claim_next(self.conn),[])
        with patch.dict(os.environ,{'REPORT_EMAIL_ENABLED':'true'}):process_next_report(self.conn)

    def test_two_accounts_receive_only_their_own_report_and_sent_is_not_repeated(self):
        from worker.email_jobs import process_next_email
        from worker.email_service import DeliveryError
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready()
            with self.conn.cursor() as cur:
                cur.execute("INSERT INTO users(email,password_hash,name,role,created_at) VALUES ('second@example.invalid','hash','Second','CLIENTE',now())")
                cur.execute("INSERT INTO domains(user_id,hostname,verification_token) VALUES (2,'second.invalid','second-token')")
                cur.execute("INSERT INTO scans(domain_id,status,created_at,target_url) VALUES (2,'COMPLETED',now(),'https://second.invalid')")
                cur.execute("INSERT INTO reports(scan_id,pdf_url,status,email_status) VALUES (2,'second.pdf','READY','PENDING')")
            self.conn.commit();(Path(folder)/'second.pdf').write_bytes(b'%PDF-1.4\nsecond')
            with patch('worker.email_jobs.send_pdf') as send:
                self.assertTrue(process_next_email(self.conn));self.assertTrue(process_next_email(self.conn))
                self.assertFalse(process_next_email(self.conn))
                self.assertEqual(['job@example.invalid','second@example.invalid'],[call.args[4] for call in send.call_args_list])
                self.assertNotEqual(send.call_args_list[0].args[3],send.call_args_list[1].args[3])
            with self.conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM reports WHERE email_status='SENT' AND sent_at IS NOT NULL")
                self.assertEqual(2,cur.fetchone()[0])

    def test_smtp_failure_retries_with_backoff_and_never_changes_scan_or_pdf(self):
        from worker.email_jobs import process_next_email
        from worker.email_service import DeliveryError
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready()
            with patch('worker.email_jobs.send_pdf',side_effect=DeliveryError('SMTP_UNAVAILABLE',retryable=True)):
                for attempt in range(3):
                    self.assertTrue(process_next_email(self.conn))
                    if attempt<2:
                        self.assertFalse(process_next_email(self.conn))
                        with self.conn.cursor() as cur:cur.execute("UPDATE reports SET email_next_attempt_at=now()-interval '1 second'")
                        self.conn.commit()
            with self.conn.cursor() as cur:
                cur.execute('SELECT s.status,r.status,r.email_status,r.email_attempt_count,r.sent_at FROM scans s JOIN reports r ON r.scan_id=s.id')
                self.assertEqual(('COMPLETED','READY','FAILED',3,None),cur.fetchone())

    def test_stale_attempt_is_fenced_and_disabled_delivery_does_not_claim(self):
        from worker.email_jobs import claim_email,finish_email,process_next_email
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready();old=claim_email(self.conn)
            with self.conn.cursor() as cur:cur.execute("UPDATE reports SET email_lease_until=now()-interval '1 second'")
            self.conn.commit();new=claim_email(self.conn)
            self.assertNotEqual(old.token,new.token)
            self.assertFalse(finish_email(self.conn,old))
            self.assertTrue(finish_email(self.conn,new))
            with patch.dict(os.environ,{'REPORT_EMAIL_ENABLED':'false'}),patch('worker.email_jobs.send_pdf') as send:
                self.assertFalse(process_next_email(self.conn));send.assert_not_called()

    def test_replaced_pdf_cannot_be_marked_sent_by_an_old_email_attempt(self):
        from worker.email_jobs import claim_email,finish_email
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready();old=claim_email(self.conn)
            with self.conn.cursor() as cur:cur.execute("UPDATE reports SET pdf_url='replacement.pdf' WHERE id=%s",(old.report_id,))
            self.conn.commit()
            self.assertFalse(finish_email(self.conn,old))

    def test_delete_waits_for_inflight_send_instead_of_committing_before_smtp(self):
        from worker.email_jobs import process_next_email
        from concurrent.futures import ThreadPoolExecutor
        import threading
        import psycopg2
        from psycopg2 import sql
        observed={};started=threading.Event()
        def delete():
            conn=psycopg2.connect(os.environ['TEST_POSTGRES_DSN'])
            try:
                with conn:
                    with conn.cursor() as cur:
                        cur.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(self.schema)))
                        cur.execute("SET LOCAL lock_timeout='5s'")
                        started.set()
                        cur.execute('UPDATE scans SET deleted_at=now() WHERE id=1')
            finally:conn.close()
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder),ThreadPoolExecutor(max_workers=1) as pool:
            self.ready()
            def send(*args):
                observed['future']=pool.submit(delete)
                started.wait(2)
                try:observed['future'].result(timeout=.2);observed['blocked']=False
                except TimeoutError:observed['blocked']=True
            with patch('worker.email_jobs.send_pdf',side_effect=send):self.assertTrue(process_next_email(self.conn))
            observed['future'].result(timeout=5)
            self.assertTrue(observed['blocked'],'Deletion committed before the in-flight SMTP side effect')

    def test_regenerated_pdf_gets_its_own_delivery_state_instead_of_old_sent(self):
        from worker.report_jobs import process_next_report
        from worker.email_jobs import process_next_email
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready()
            with patch('worker.email_jobs.send_pdf'):process_next_email(self.conn)
            with self.conn.cursor() as cur:
                cur.execute("UPDATE reports SET status='PENDING' WHERE scan_id=1")
            self.conn.commit()
            self.assertTrue(process_next_report(self.conn))
            with self.conn.cursor() as cur:
                cur.execute("SELECT email_status,email_attempt_count FROM reports WHERE scan_id=1")
                self.assertEqual(('PENDING',0),cur.fetchone())

    def attempts(self):
        with self.conn.cursor() as cur:
            cur.execute("""SELECT attempt,status,failure_code,recipient,scan_id,generation_version,pdf_key,
                attempted_at<=finished_at FROM report_email_deliveries ORDER BY id""")
            return cur.fetchall()

    def test_each_finished_attempt_is_audited_without_smtp_detail(self):
        from worker.email_jobs import process_next_email
        from worker.email_service import DeliveryError
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready()
            outcomes=[DeliveryError('SMTP_UNAVAILABLE',retryable=True),None]
            with patch('worker.email_jobs.send_pdf',side_effect=outcomes):
                self.assertTrue(process_next_email(self.conn))
                with self.conn.cursor() as cur:cur.execute("UPDATE reports SET email_next_attempt_at=now()-interval '1 second'")
                self.conn.commit()
                self.assertTrue(process_next_email(self.conn))
            with self.conn.cursor() as cur:
                cur.execute('SELECT pdf_url,generation_version FROM reports');key,version=cur.fetchone()
            self.assertEqual([(1,'RETRY','SMTP_UNAVAILABLE','job@example.invalid',1,version,key,True),
                              (2,'SENT',None,'job@example.invalid',1,version,key,True)],self.attempts())
            # A permanent failure on a new request is recorded as FAILED.
            with self.conn.cursor() as cur:
                cur.execute("UPDATE reports SET email_status='PENDING',email_attempt_count=0,sent_at=NULL")
            self.conn.commit()
            with patch('worker.email_jobs.send_pdf',side_effect=DeliveryError('SMTP_RECIPIENT_REJECTED')):
                self.assertTrue(process_next_email(self.conn))
            self.assertEqual((1,'FAILED','SMTP_RECIPIENT_REJECTED'),self.attempts()[-1][:3])
            with self.conn.cursor() as cur:
                cur.execute('SELECT s.status,r.status,r.email_status FROM scans s JOIN reports r ON r.scan_id=s.id')
                self.assertEqual(('COMPLETED','READY','FAILED'),cur.fetchone())

    def test_fenced_out_attempt_writes_no_audit_row(self):
        from worker.email_jobs import claim_email,finish_email
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready();old=claim_email(self.conn)
            with self.conn.cursor() as cur:cur.execute("UPDATE reports SET email_lease_until=now()-interval '1 second'")
            self.conn.commit();new=claim_email(self.conn)
            self.assertFalse(finish_email(self.conn,old))
            self.assertEqual([],self.attempts())
            self.assertTrue(finish_email(self.conn,new))
            self.assertEqual([(2,'SENT')],[row[:2] for row in self.attempts()])

    def test_invalid_smtp_configuration_claims_nothing_and_keeps_pending(self):
        from worker.email_jobs import process_next_email
        import worker.email_jobs as jobs
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready()
            for broken in ({'SMTP_HOST':''},{'REPORT_FROM_EMAIL':'not-an-address'},
                           {'SMTP_USER':'user','SMTP_PASSWORD':'secret-password','SMTP_TLS_MODE':'starttls',
                            'SMTP_PASSWORD_FILE':'/run/secrets/smtp'}):
                with patch.dict(os.environ,broken),patch('worker.email_jobs.send_pdf') as send,\
                        self.assertLogs('worker.email_jobs',level='ERROR') as logs:
                    jobs._config_logged=False
                    self.assertFalse(process_next_email(self.conn));self.assertFalse(process_next_email(self.conn))
                    send.assert_not_called()
                self.assertEqual(1,len(logs.output))
                self.assertNotIn('secret-password',logs.output[0])
                with self.conn.cursor() as cur:
                    cur.execute('SELECT s.status,r.email_status,r.email_attempt_count FROM scans s JOIN reports r ON r.scan_id=s.id')
                    self.assertEqual(('COMPLETED','PENDING',0),cur.fetchone())
            with patch('worker.email_jobs.send_pdf'):self.assertTrue(process_next_email(self.conn))
            self.assertEqual([(1,'SENT')],[row[:2] for row in self.attempts()])

    def expire_lease(self,**columns):
        sets=''.join(f',{name}=%({name})s' for name in columns)
        with self.conn.cursor() as cur:
            cur.execute("UPDATE reports SET email_lease_until=now()-interval '1 second'"+sets,columns)
        self.conn.commit()

    def test_orphaned_lease_is_released_without_counting_when_smtp_is_misconfigured(self):
        from worker.email_jobs import claim_email
        from worker.report_jobs import claim_report
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready();self.assertIsNotNone(claim_email(self.conn))
            self.expire_lease()  # worker died mid-send
            with patch.dict(os.environ,{'SMTP_HOST':''}):
                self.assertIsNone(claim_email(self.conn))
            with self.conn.cursor() as cur:
                cur.execute('SELECT email_status,email_attempt_count,email_worker_token,email_lease_until FROM reports')
                self.assertEqual(('PENDING',1,None,None),cur.fetchone())
                cur.execute("UPDATE reports SET status='PENDING'")  # regeneration requested
            self.conn.commit()
            self.assertEqual([],self.attempts())
            self.assertIsNotNone(claim_report(self.conn))

    def test_exhausted_orphaned_attempt_fails_and_is_audited_even_when_misconfigured(self):
        from worker.email_jobs import claim_email
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready();claim_email(self.conn)
            with self.conn.cursor() as cur:
                cur.execute("UPDATE reports SET email_attempt_count=3,email_lease_until=now()-interval '1 second' RETURNING email_lease_until+interval '1 second'")
                lease=cur.fetchone()[0]
            self.conn.commit()
            with patch.dict(os.environ,{'SMTP_HOST':''}):
                self.assertIsNone(claim_email(self.conn))
            with self.conn.cursor() as cur:
                cur.execute('SELECT s.status,r.status,r.email_status,r.email_failure_code FROM scans s JOIN reports r ON r.scan_id=s.id')
                self.assertEqual(('COMPLETED','READY','FAILED','EMAIL_ATTEMPTS_EXHAUSTED'),cur.fetchone())
                # Claim time is derived from the lease (lease - 10 min).
                cur.execute("SELECT attempted_at=%s-interval '10 minutes'-interval '1 second' FROM report_email_deliveries",(lease,))
                self.assertTrue(cur.fetchone()[0])
            self.assertEqual([(3,'FAILED','EMAIL_ATTEMPTS_EXHAUSTED','job@example.invalid')],[row[:4] for row in self.attempts()])
            self.assertIsNone(claim_email(self.conn))
            self.assertEqual(1,len(self.attempts()))

    def test_configuration_race_during_send_is_retried_not_failed(self):
        from worker.email_jobs import process_next_email
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{**SMTP,'REPORT_EMAIL_ENABLED':'true','REPORTS_DIR':folder}),patch('worker.report_service.REPORTS_DIR',folder):
            self.ready()
            # Valid at claim time, invalid when send_pdf reloads it (real send_pdf).
            with patch('worker.email_jobs.smtp_ready',return_value=True),patch.dict(os.environ,{'SMTP_HOST':''}),                    patch('worker.email_service.smtplib.SMTP') as smtp:
                self.assertTrue(process_next_email(self.conn))
                smtp.assert_not_called()
            with self.conn.cursor() as cur:
                cur.execute('SELECT email_status,email_attempt_count FROM reports')
                self.assertEqual(('PENDING',1),cur.fetchone())
            self.assertEqual([(1,'RETRY','SMTP_CONFIGURATION_INVALID')],[row[:3] for row in self.attempts()])
