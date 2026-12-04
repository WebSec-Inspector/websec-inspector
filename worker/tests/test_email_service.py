import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock


class EmailServiceTests(unittest.TestCase):
    def environment(self):
        return patch.dict(os.environ,{'SMTP_HOST':'localhost','SMTP_PORT':'1025','SMTP_TLS_MODE':'none',
            'SMTP_USER':'','SMTP_PASSWORD':'','SMTP_PASSWORD_FILE':'','SMTP_TIMEOUT_SECONDS':'15',
            'REPORT_FROM_EMAIL':'reports@example.invalid'})

    def test_attachment_recipient_and_stable_message_id_are_explicit(self):
        from worker.email_service import send_pdf
        with self.environment(), tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'report.pdf';path.write_bytes(b'%PDF-1.4\nexample')
            with patch('worker.email_service.smtplib.SMTP') as smtp:
                smtp.return_value.__enter__.return_value.send_message.return_value={}
                for _ in range(2):send_pdf(7,42,1,path,'owner@example.invalid')
                server=smtp.return_value.__enter__.return_value
                messages=[call.args[0] for call in server.send_message.call_args_list]
                self.assertEqual('owner@example.invalid',messages[0]['To'])
                self.assertEqual(messages[0]['Message-ID'],messages[1]['Message-ID'])
                attachment=list(messages[0].iter_attachments())[0]
                self.assertEqual(path.read_bytes(),attachment.get_payload(decode=True))
                self.assertEqual('websec-scan-42.pdf',attachment.get_filename())

    def test_tls_is_independent_of_auth_and_credentials_never_use_plaintext(self):
        from worker.email_service import send_pdf, DeliveryError
        with self.environment(),tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'r.pdf';path.write_bytes(b'%PDF-1.4')
            with patch.dict(os.environ,{'SMTP_TLS_MODE':'starttls'}),patch('worker.email_service.smtplib.SMTP') as smtp:
                smtp.return_value.__enter__.return_value.send_message.return_value={}
                send_pdf(1,1,1,path,'owner@example.invalid')
                smtp.return_value.__enter__.return_value.starttls.assert_called_once()
            with patch.dict(os.environ,{'SMTP_USER':'secret-user','SMTP_PASSWORD':'secret-password'}),patch('worker.email_service.smtplib.SMTP') as smtp:
                with self.assertRaises(DeliveryError):send_pdf(1,1,1,path,'owner@example.invalid')
                smtp.assert_not_called()

    def test_file_errors_and_invalid_recipient_are_delivery_failures_without_network(self):
        from worker.email_service import send_pdf, DeliveryError
        with self.environment(),patch('worker.email_service.smtplib.SMTP') as smtp:
            with self.assertRaises(DeliveryError):send_pdf(1,1,1,Path('/missing/report.pdf'),'owner@example.invalid')
            with self.assertRaises(DeliveryError):send_pdf(1,1,1,Path('/missing/report.pdf'),'a@example.invalid\nBcc: other@example.invalid')
            smtp.assert_not_called()

    def test_quit_error_after_data_acceptance_does_not_turn_success_into_retry(self):
        import smtplib
        from worker.email_service import send_pdf
        with self.environment(), tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'r.pdf';path.write_bytes(b'%PDF-1.4')
            with patch('worker.email_service.smtplib.SMTP') as smtp:
                smtp.return_value.__enter__.return_value.send_message.return_value={}
                smtp.return_value.__exit__.side_effect=smtplib.SMTPResponseException(421,b'closing')
                send_pdf(1,1,1,path,'owner@example.invalid')

    def test_password_file_is_read_like_a_docker_secret(self):
        from worker.email_service import send_pdf, config_errors
        with self.environment(),tempfile.TemporaryDirectory() as folder:
            secret=Path(folder)/'smtp_password';secret.write_bytes(b'file-secret\n')
            path=Path(folder)/'r.pdf';path.write_bytes(b'%PDF-1.4')
            with patch.dict(os.environ,{'SMTP_TLS_MODE':'starttls','SMTP_USER':'mailer','SMTP_PASSWORD_FILE':str(secret)}),\
                    patch('worker.email_service.smtplib.SMTP') as smtp:
                self.assertEqual([],config_errors())
                smtp.return_value.__enter__.return_value.send_message.return_value={}
                send_pdf(1,1,1,path,'owner@example.invalid')
                smtp.return_value.__enter__.return_value.login.assert_called_once_with('mailer','file-secret')

    def test_configuration_errors_are_explicit_and_never_echo_secrets(self):
        from worker.email_service import config_errors, validate_config, DeliveryError
        with self.environment(),tempfile.TemporaryDirectory() as folder:
            self.assertEqual([],config_errors())
            secret=Path(folder)/'smtp_password';secret.write_text('file-secret')
            with patch.dict(os.environ,{'SMTP_TLS_MODE':'starttls','SMTP_USER':'mailer',
                                        'SMTP_PASSWORD':'inline-secret','SMTP_PASSWORD_FILE':str(secret)}):
                errors=config_errors()
                self.assertTrue(any('SMTP_PASSWORD_FILE' in e for e in errors))
                self.assertNotIn('inline-secret',' '.join(errors));self.assertNotIn('file-secret',' '.join(errors))
                with self.assertRaises(DeliveryError) as raised:validate_config()
                self.assertEqual('SMTP_CONFIGURATION_INVALID',raised.exception.code)
                self.assertTrue(raised.exception.retryable)
            with patch.dict(os.environ,{'SMTP_TLS_MODE':'starttls','SMTP_USER':'mailer','SMTP_PASSWORD_FILE':str(Path(folder)/'missing')}):
                self.assertTrue(config_errors())
            for broken in ({'SMTP_HOST':' '},{'SMTP_PORT':'x'},{'SMTP_TIMEOUT_SECONDS':'0'},{'SMTP_TLS_MODE':'ssl'},
                           {'REPORT_FROM_EMAIL':''},{'SMTP_USER':'mailer'}):
                with patch.dict(os.environ,broken):self.assertTrue(config_errors(),broken)
