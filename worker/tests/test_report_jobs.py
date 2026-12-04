"""Reports are durable jobs independent of ZAP and scan outcome."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_scan_jobs


@unittest.skipUnless(os.getenv('TEST_POSTGRES_DSN'), 'TEST_POSTGRES_DSN not configured')
class ReportJobsTests(unittest.TestCase):
    setUp = test_scan_jobs.ScanJobTests.setUp
    tearDown = test_scan_jobs.ScanJobTests.tearDown

    def completed(self):
        from worker.scan_jobs import claim_next, complete
        complete(self.conn, claim_next(self.conn), [])

    def test_completion_atomically_schedules_report_and_restart_can_claim_it(self):
        self.completed()
        with self.conn.cursor() as cur:
            cur.execute('SELECT status FROM reports WHERE scan_id=1')
            self.assertEqual(('PENDING',), cur.fetchone())
        self.conn.commit()
        from worker.report_jobs import process_next_report
        with tempfile.TemporaryDirectory() as folder, patch('worker.report_service.REPORTS_DIR', folder):
            self.assertTrue(process_next_report(self.conn))
            self.assertFalse(process_next_report(self.conn))
            with self.conn.cursor() as cur:
                cur.execute('SELECT status,pdf_url FROM reports WHERE scan_id=1')
                status, key = cur.fetchone()
                self.assertEqual('READY', status)
                self.assertTrue((Path(folder) / key).read_bytes().startswith(b'%PDF-'))

    def report_target(self):
        from worker.report_jobs import process_next_report
        with patch('worker.report_jobs.generate_pdf_report', return_value='/nonexistent/scan.pdf') as pdf:
            self.assertTrue(process_next_report(self.conn))
        return pdf.call_args.kwargs['metadata']['target']

    def test_report_shows_the_persisted_target_url(self):
        with self.conn.cursor() as cur:
            cur.execute("UPDATE scans SET target_url='http://example.invalid:8080/loja?x=1', submitted_url='HTTP://example.invalid:8080/loja?x=1#topo' WHERE id=1")
        self.conn.commit()
        self.completed()
        self.assertEqual('http://example.invalid:8080/loja?x=1', self.report_target())

    def test_legacy_report_marks_the_target_as_inferred(self):
        # A fixture não informa submitted_url, como um scan anterior à migration 011.
        self.completed()
        self.assertEqual('https://example.invalid (inferido; URL original não registrada)', self.report_target())

    def test_same_report_contains_persisted_target_and_saved_cvss(self):
        self.completed()
        vector='CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N'
        target='http://example.invalid:8080/app?mode=1'
        with self.conn.cursor() as cur:
            cur.execute('UPDATE scans SET target_url=%s,submitted_url=%s WHERE id=1',(target,target))
            cur.execute("INSERT INTO findings(scan_id,owasp_category,description,cvss_score,severity) VALUES(1,'A01','Evidence',3,'LOW') RETURNING id")
            finding_id=cur.fetchone()[0]
            cur.execute("""INSERT INTO finding_cvss_assessments(finding_id,version,vector,base_score,severity,justification,assessed_by,revision)
                VALUES(%s,'4.0',%s,9.3,'CRITICAL','Reviewed',1,1)""",(finding_id,vector))
        self.conn.commit()
        from worker.report_jobs import process_next_report
        with patch('worker.report_jobs.generate_pdf_report',return_value='/nonexistent/scan.pdf') as pdf:
            self.assertTrue(process_next_report(self.conn))
        self.assertEqual(target,pdf.call_args.kwargs['metadata']['target'])
        row=pdf.call_args.args[2][0]
        self.assertEqual(vector,row['cvss_vector'])
        self.assertEqual(9.3,row['cvss_base_score'])
        self.assertEqual(3,row['cvss_score'])

    def test_pdf_failure_preserves_completed_scan_and_supports_explicit_retry(self):
        self.completed()
        from worker.report_jobs import process_next_report
        with patch('worker.report_jobs.generate_pdf_report', side_effect=OSError('private path')):
            self.assertTrue(process_next_report(self.conn))
        with self.conn.cursor() as cur:
            cur.execute('SELECT s.status,r.status,r.failure_code FROM scans s JOIN reports r ON r.scan_id=s.id')
            self.assertEqual(('COMPLETED','FAILED','PDF_GENERATION_FAILED'), cur.fetchone())
            cur.execute("UPDATE reports SET status='PENDING' WHERE scan_id=1")
        self.conn.commit()
        with tempfile.TemporaryDirectory() as folder, patch('worker.report_service.REPORTS_DIR', folder):
            self.assertTrue(process_next_report(self.conn))
        with self.conn.cursor() as cur:
            cur.execute('SELECT status FROM reports')
            self.assertEqual(('READY',),cur.fetchone())

    def test_expired_report_attempt_is_fenced_and_does_not_replace_newer_result(self):
        self.completed()
        from worker.report_jobs import claim_report, finish_report
        old = claim_report(self.conn)
        with self.conn.cursor() as cur:
            cur.execute("UPDATE reports SET lease_until=now()-interval '1 second'")
        self.conn.commit()
        new = claim_report(self.conn)
        self.assertNotEqual(old.token,new.token)
        self.assertFalse(finish_report(self.conn,old,'old.pdf'))
        self.assertTrue(finish_report(self.conn,new,'new.pdf'))
        self.assertIsNone(claim_report(self.conn))

    def test_repeated_worker_crashes_stop_after_three_claims_without_changing_scan(self):
        self.completed()
        from worker.report_jobs import claim_report
        for _ in range(3):
            self.assertIsNotNone(claim_report(self.conn))
            with self.conn.cursor() as cur:
                cur.execute("UPDATE reports SET lease_until=now()-interval '1 second'")
            self.conn.commit()
        self.assertIsNone(claim_report(self.conn))
        with self.conn.cursor() as cur:
            cur.execute('SELECT s.status,r.status,r.attempt_count FROM scans s JOIN reports r ON r.scan_id=s.id')
            self.assertEqual(('COMPLETED','FAILED',3),cur.fetchone())

    def test_pdf_fingerprint_matches_findings_recomputed_from_database(self):
        from psycopg2.extras import RealDictCursor
        from worker.scan_jobs import claim_next, complete
        from worker.zap_parser import parse_zap_alerts
        from worker import report_service
        from worker.report_jobs import process_next_report
        import test_report_pdf
        alerts = [{'alert': 'XSS <script>', 'risk': 'High', 'pluginId': '40012', 'method': 'POST',
                   'url': 'https://example.invalid/a', 'cweid': '79', 'timestamp': '2026-01-02T03:04:05Z'},
                  {'alert': 'Header', 'risk': 'Low', 'pluginId': '10038', 'alertRef': '10038-1',
                   'method': 'GET', 'url': 'https://example.invalid/b', 'cweid': '693'}]
        complete(self.conn, claim_next(self.conn), parse_zap_alerts(alerts))
        # Sessão fora de UTC: exercita a conversão e a reprodutibilidade entre fusos.
        with self.conn.cursor() as cur:
            cur.execute("SET TimeZone='America/Sao_Paulo'")
        self.conn.commit()
        captured, build_patch = test_report_pdf.capture_story()
        with tempfile.TemporaryDirectory() as folder, patch('worker.report_service.REPORTS_DIR', folder), build_patch:
            self.assertTrue(process_next_report(self.conn))
        with self.conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute('SELECT * FROM findings WHERE scan_id=1')
            rows = [dict(row) for row in reversed(cur.fetchall())]
            cur.execute('SELECT status,pdf_url FROM reports WHERE scan_id=1')
            report = cur.fetchone()
            self.assertEqual(-3, rows[-1]['execution_timestamp'].utcoffset().total_seconds() // 3600)
            cur.execute("SET TimeZone='UTC'")
            cur.execute('SELECT * FROM findings WHERE scan_id=1')
            utc_rows = [dict(row) for row in cur.fetchall()]
        self.assertEqual('READY', report['status'])
        self.assertEqual(2, len(rows))
        text = '\n'.join(captured)
        self.assertIn(report_service.findings_fingerprint(1, rows), text)
        self.assertEqual(report_service.findings_fingerprint(1, rows), report_service.findings_fingerprint(1, utc_rows))
        self.assertIn('Identificador da emissão: ' + report['pdf_url'], text)
        for row in rows:
            self.assertIn(f'ID do achado persistido: {row["id"]}', text)
        self.assertIn('Regra ZAP (pluginId/alertRef): 10038-1', text)
        self.assertIn('Horário do alerta ZAP (UTC): 2026-01-02T03:04:05+00:00', text)
