"""Check the VM pull channel using local GitHub and deployment doubles."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'pull-release.py'
SHA = 'b' * 40


class PullReleaseTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('pull_release', SCRIPT)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / '.env').touch()
        (self.root / '.release.env').write_text(f"IMAGE_TAG=sha-{'a' * 40}\n")

    def exercise(self, jobs, heads=(SHA, SHA), failure=None):
        run = {
            'id': 42, 'head_branch': 'main', 'head_sha': SHA, 'event': 'push',
            'conclusion': 'success', 'head_repository': {'full_name': self.module.REPO},
        }
        with (
            patch.object(self.module, 'main_revision', side_effect=heads),
            patch.object(self.module, 'get_json', side_effect=[{'workflow_runs': [run]}, {'jobs': jobs}]),
            patch.object(self.module, 'download', return_value=b'fixture'),
            patch.object(self.module.subprocess, 'run', side_effect=failure) as deploy,
        ):
            self.module.poll(self.root)
            return deploy.call_count

    def test_skipped_production_gate_keeps_vm_unchanged(self):
        count = self.exercise([{'name': self.module.GATE, 'conclusion': 'skipped'}])
        self.assertEqual(0, count)
        self.assertFalse((self.root / 'releases').exists())

    def test_new_head_while_preparing_prevents_stale_deploy(self):
        count = self.exercise([{'name': self.module.GATE, 'conclusion': 'success'}], heads=(SHA, 'c' * 40))
        self.assertEqual(0, count)
        self.assertFalse((self.root / '.pull-attempt').exists())

    def test_only_attempts_an_authorized_sha_once(self):
        jobs = [{'name': self.module.GATE, 'conclusion': 'success'}]
        self.assertEqual(1, self.exercise(jobs))
        self.assertEqual(0, self.exercise(jobs))
        self.assertEqual(SHA, (self.root / '.pull-attempt').read_text().strip())
