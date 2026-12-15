import tempfile
import unittest
import re
from pathlib import Path
from unittest.mock import patch
from worker import report_service


class ReportPdfTests(unittest.TestCase):
    def test_cover_and_executive_summary_are_on_separate_pages(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service,'REPORTS_DIR',folder):
            path=report_service.generate_pdf_report(7,'example.invalid',[],
                metadata={'target':'http://example.invalid:8080/app?mode=1'},file_key='cover.pdf')
            pages=re.findall(rb'/Type\s*/Page\b',Path(path).read_bytes())
            self.assertEqual(2,len(pages))

    def test_empty_report_and_untrusted_long_evidence_generate_without_markup_execution(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service,'REPORTS_DIR',folder):
            path = report_service.generate_pdf_report(1,'<img src="https://example.invalid">',[],
                metadata={'status':'COMPLETED','started_at':None,'finished_at':None},file_key='safe.pdf')
            self.assertTrue(Path(path).read_bytes().startswith(b'%PDF-'))
            finding = {'owasp_category':'A01','title':'Ação <script> & teste','severity':'LOW',
                'description':'texto & <tag> ' * 300,'cvss_score':3.0,'recommendation':'Corrigir',
                'evidence':'a'*10000,'affected_url':'https://example.invalid/'+'x'*1000}
            path=report_service.generate_pdf_report(2,'example.invalid',[finding],metadata={'status':'COMPLETED'},file_key='long.pdf')
            self.assertGreater(Path(path).stat().st_size,5000)
            self.assertEqual([],list(Path(folder).glob('*.tmp')))

    def test_failed_build_never_publishes_partial_pdf(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service,'REPORTS_DIR',folder):
            final=Path(folder)/'existing.pdf'
            final.write_bytes(b'previous')
            with patch.object(report_service.SimpleDocTemplate,'build',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    report_service.generate_pdf_report(1,'example.invalid',[],metadata={},file_key='existing.pdf')
            self.assertEqual(b'previous',final.read_bytes())
            self.assertEqual([final],list(Path(folder).iterdir()))

    def test_oversized_pdf_is_not_published_as_a_ready_file(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service,'REPORTS_DIR',folder):
            def huge(doc, *args, **kwargs):
                with open(doc.filename,'wb') as stream:
                    stream.write(b'%PDF-1.4')
                    stream.seek(32*1024*1024)
                    stream.write(b'x')
            with patch.object(report_service.SimpleDocTemplate,'build',autospec=True,side_effect=huge):
                with self.assertRaisesRegex(ValueError,'size'):
                    report_service.generate_pdf_report(1,'example.invalid',[],file_key='huge.pdf')
            self.assertEqual([],list(Path(folder).iterdir()))

def story_texts(story):
    """Texto simples de parágrafos e células de tabela do story (PDF comprimido não é legível)."""
    texts = []
    for flowable in story:
        if hasattr(flowable, 'getPlainText'):
            texts.append(flowable.getPlainText())
        for row in getattr(flowable, '_cellvalues', ()):
            texts.extend(story_texts(row))
    return texts


def capture_story():
    """Patch de build que registra o story e ainda gera o PDF real."""
    captured = []
    real_build = report_service.SimpleDocTemplate.build
    def build(doc, story, *args, **kwargs):
        captured.extend(story_texts(story))
        return real_build(doc, story, *args, **kwargs)
    return captured, patch.object(report_service.SimpleDocTemplate, 'build', autospec=True, side_effect=build)


def sample_findings():
    from datetime import datetime, timezone
    base = {'description': 'Descrição', 'recommendation': 'Corrigir', 'confidence': 'Medium',
            'affected_parameter': None, 'evidence': '<b>x</b>', 'cwe_id': '79', 'wasc_id': '8',
            'technical_reference': None, 'scan_id': 7}
    return [
        dict(base, id=11, title='XSS', owasp_category='CWE-79', severity='HIGH', cvss_score=8.5,
             affected_url='https://example.invalid/a', zap_rule_id='40012', http_method='POST',
             execution_timestamp=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)),
        dict(base, id=12, title='Header', owasp_category='CWE-693', severity='LOW', cvss_score=3.0,
             affected_url='https://example.invalid/a', zap_rule_id='10038-1', http_method='GET',
             execution_timestamp=None),
        dict(base, id=13, title='XSS 2', owasp_category='CWE-79', severity='MEDIUM', cvss_score=5.5,
             affected_url='https://example.invalid/b', zap_rule_id=None, http_method=None,
             execution_timestamp=None),
    ]


class FindingsFingerprintTests(unittest.TestCase):
    def test_fingerprint_is_deterministic_and_independent_of_input_order(self):
        findings = sample_findings()
        first = report_service.findings_fingerprint(7, findings)
        self.assertRegex(first, r'^[0-9a-f]{64}$')
        self.assertEqual(first, report_service.findings_fingerprint(7, list(reversed(findings))))
        reordered_keys = [dict(reversed(list(f.items()))) for f in findings]
        self.assertEqual(first, report_service.findings_fingerprint(7, reordered_keys))

    def test_fingerprint_changes_when_any_persisted_field_or_scan_changes(self):
        from decimal import Decimal
        findings = sample_findings()
        original = report_service.findings_fingerprint(7, findings)
        self.assertNotEqual(original, report_service.findings_fingerprint(8, findings))
        for key, value in [('evidence', '<b>y</b>'), ('severity', 'MEDIUM'), ('id', 99),
                           ('http_method', 'PUT'), ('cvss_score', 8.6), ('zap_rule_id', '40014')]:
            changed = sample_findings()
            changed[0][key] = value
            self.assertNotEqual(original, report_service.findings_fingerprint(7, changed), key)
        self.assertNotEqual(original, report_service.findings_fingerprint(7, findings[:2]))
        # Mesma grandeza numérica em tipos diferentes não altera a impressão digital.
        same = sample_findings()
        same[0]['cvss_score'] = Decimal('8.50')
        self.assertEqual(original, report_service.findings_fingerprint(7, same))

    def test_fingerprint_does_not_depend_on_emission_time(self):
        findings = sample_findings()
        expected = report_service.findings_fingerprint(7, findings)
        captured, build_patch = capture_story()
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service, 'REPORTS_DIR', folder), build_patch:
            report_service.generate_pdf_report(7, 'example.invalid', findings, file_key='a.pdf')
            report_service.generate_pdf_report(7, 'example.invalid', findings, file_key='b.pdf')
        self.assertEqual(2, sum(expected in line for line in captured))


    def test_fingerprint_does_not_depend_on_decimal_context_precision(self):
        import decimal
        findings = sample_findings()
        findings[0]['cvss_score'] = decimal.Decimal('8.123456789')
        expected = report_service.findings_fingerprint(7, findings)
        with decimal.localcontext() as context:
            context.prec = 3
            self.assertEqual(expected, report_service.findings_fingerprint(7, findings))
        self.assertIn(b'{"n":"8.123456789"}', report_service.canonical_findings(7, findings))

    def test_numbers_do_not_collide_with_text_and_equal_numbers_match(self):
        from decimal import Decimal
        def fingerprint(value):
            return report_service.findings_fingerprint(7, [{'id': 1, 'cvss_score': value}])
        self.assertNotEqual(fingerprint(5.0), fingerprint('5'))
        self.assertNotEqual(fingerprint(5), fingerprint('5'))
        self.assertNotEqual(fingerprint(True), fingerprint(1))
        self.assertEqual(fingerprint(5), fingerprint(5.0))
        self.assertEqual(fingerprint(5), fingerprint(Decimal('5.00')))


class ExecutiveSummaryTests(unittest.TestCase):
    def test_findings_without_url_are_counted_separately(self):
        findings = [{'severity': 'HIGH', 'affected_url': 'https://e.invalid'},
                    {'severity': 'LOW', 'affected_url': None}, {'severity': 'LOW'}]
        text = '\n'.join(report_service.executive_summary_lines(findings))
        self.assertIn('Em 2 achado(s) a URL afetada não foi registrada.', text)

    def test_column_outside_version_1_does_not_change_fingerprint(self):
        findings = sample_findings()
        extended = [dict(f, new_column='x') for f in findings]
        self.assertEqual(report_service.findings_fingerprint(7, findings),
                         report_service.findings_fingerprint(7, extended))

    def test_missing_urls_categories_and_informational_only_are_worded_accurately(self):
        findings = [{'severity': 'INFORMATIONAL', 'owasp_category': 'N/A', 'affected_url': None},
                    {'severity': 'INFORMATIONAL', 'owasp_category': None, 'affected_url': ''}]
        text = '\n'.join(report_service.executive_summary_lines(findings))
        self.assertIn('a URL afetada não foi registrada', text)
        self.assertNotIn('0 URL', text)
        self.assertIn('Não há achados com risco classificado', text)
        self.assertNotIn('Maior severidade', text)
        self.assertIn('Nenhum achado possui mapeamento OWASP ou identificador CWE/WASC registrado.', text)

    def test_na_category_is_excluded_from_top_categories(self):
        findings = [{'severity': 'LOW', 'owasp_category': 'N/A', 'affected_url': 'https://e.invalid'}] * 3 + \
                   [{'severity': 'MEDIUM', 'owasp_category': 'WASC-15', 'affected_url': 'https://e.invalid'}]
        text = '\n'.join(report_service.executive_summary_lines(findings))
        self.assertIn('Classificações registradas mais frequentes (OWASP/CWE/WASC): WASC-15 (1).', text)
        self.assertIn('Maior severidade encontrada: MEDIUM (1 achado(s)).', text)


class ReportContentTests(unittest.TestCase):
    def test_pdf_contains_methodology_traceability_and_zap_identifiers(self):
        findings = sample_findings()
        captured, build_patch = capture_story()
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service, 'REPORTS_DIR', folder), build_patch:
            path = report_service.generate_pdf_report(7, 'example.invalid', findings,
                metadata={'status': 'COMPLETED'}, file_key='scan-7-token-abc.pdf')
            self.assertTrue(Path(path).read_bytes().startswith(b'%PDF-'))
        text = '\n'.join(captured)
        fingerprint = report_service.findings_fingerprint(7, findings)
        for expected in ['Identificador da emissão: scan-7-token-abc.pdf', fingerprint,
                         'Metodologia de classificação', 'Não emitido pelo ZAP',
                         'Foram registrados 3 achado(s) em 2 URL(s) afetada(s) distinta(s).',
                         'Maior severidade encontrada: HIGH (1 achado(s)).',
                         'Classificações registradas mais frequentes (OWASP/CWE/WASC): CWE-79 (2), CWE-693 (1).',
                         'ID do achado persistido: 11', 'Regra ZAP (pluginId/alertRef): 40012',
                         'Método HTTP: POST', 'Horário do alerta ZAP (UTC): 2026-01-02T03:04:05+00:00',
                         'Regra ZAP (pluginId/alertRef): Não registrado', '<b>x</b>']:
            self.assertIn(expected, text)
        # Mapeamento vem da fonte única do parser.
        from worker.zap_parser import RISK_LEVELS
        for risk, (severity, score) in RISK_LEVELS.items():
            self.assertIn(risk.capitalize(), captured)
            self.assertIn(f'{score:.1f}', captured)
        self.assertNotIn('CRITICAL', [severity for severity, _ in RISK_LEVELS.values()])

    def test_zero_findings_summary_is_worded_without_claiming_safety(self):
        captured, build_patch = capture_story()
        with tempfile.TemporaryDirectory() as folder, patch.object(report_service, 'REPORTS_DIR', folder), build_patch:
            report_service.generate_pdf_report(9, 'example.invalid', [], metadata={}, file_key='zero.pdf')
        text = '\n'.join(captured)
        self.assertIn('Nenhum achado foi persistido para esta varredura', text)
        self.assertIn('não garante ausência de vulnerabilidades', text)
        self.assertIn(report_service.findings_fingerprint(9, []), text)
        self.assertNotIn('Maior severidade', text)

    def test_pdf_shows_actual_cvss_vector_version_and_manual_basis_separately_from_zap(self):
        captured=[];original=report_service.SimpleDocTemplate.build
        def capture(doc,story,*args,**kwargs):
            captured.extend(item.getPlainText() for item in story if hasattr(item,'getPlainText'))
            return original(doc,story,*args,**kwargs)
        row={'title':'Example','severity':'LOW','cvss_score':3.0,'cvss_version':'4.0',
             'cvss_vector':'CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:H/VI:H/VA:H/SC:N/SI:N/SA:N',
             'cvss_base_score':9.3,'cvss_severity':'CRITICAL','cvss_justification':'Impacto confirmado'}
        with tempfile.TemporaryDirectory() as folder,patch.object(report_service,'REPORTS_DIR',folder),patch.object(report_service.SimpleDocTemplate,'build',autospec=True,side_effect=capture):
            report_service.generate_pdf_report(1,'example.invalid',[row])
        text=' '.join(captured)
        self.assertIn('CVSS 4.0 Base',text);self.assertIn(row['cvss_vector'],text)
        self.assertIn('9.3',text);self.assertIn('Impacto confirmado',text)
