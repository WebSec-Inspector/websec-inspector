"""Exercise deployment state transitions without network or a Docker daemon."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy.sh"
OLD_SHA = "a" * 40
NEW_SHA = "b" * 40


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.release = self.root / "releases" / NEW_SHA
        self.release.mkdir(parents=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.events = self.root / "events"
        self.running_services = self.root / "running-services"
        (self.root / ".env").write_text("SITE_HOST=example.test\n")
        (self.release / "compose.yml").write_text("services: {}\n")
        (self.release / "Caddyfile").write_text("example.test {}\n")
        (self.release / "backup.sh").write_text("#!/bin/bash\nexit 0\n")
        for command in ("docker", "curl"):
            fake = self.bin / command
            fake.write_text("#!/usr/bin/env python3\n" + '''
import json, os, pathlib, sys
args = sys.argv[1:]
tag = ''
for index, arg in enumerate(args):
    if arg == '--env-file':
        file = pathlib.Path(args[index+1])
        if file.exists():
            for line in file.read_text().splitlines():
                if line.startswith('IMAGE_TAG='): tag = line.split('=', 1)[1]
with open(os.environ['EVENTS'], 'a') as output:
    output.write(json.dumps({'command': pathlib.Path(sys.argv[0]).name, 'args': args, 'tag': tag}) + '\\n')
running_file = pathlib.Path(os.environ['RUNNING_SERVICES_FILE'])
if 'ps' in args:
    if running_file.exists():
        print(running_file.read_text(), end='')
    sys.exit(0)
if 'stop' in args:
    stopped = set(args[args.index('stop') + 1:])
    current = set(running_file.read_text().splitlines()) if running_file.exists() else set()
    running_file.write_text('\\n'.join(sorted(current - stopped)) + ('\\n' if current - stopped else ''))
if 'pull' in args and os.environ.get('FAIL_PULL') == '1': sys.exit(12)
if 'up' in args and tag.endswith('b' * 40) and os.environ.get('FAIL_UP') == '1': sys.exit(13)
if '--preflight' in args and os.environ.get('FAIL_PREFLIGHT') == '1': sys.exit(16)
if 'run' in args and 'migrate' in args and '--preflight' not in args and os.environ.get('FAIL_MIGRATION') == '1': sys.exit(14)
if 'up' in args and args[-1] != 'redis' and tag.endswith('b' * 40) and os.environ.get('FAIL_APP') == '1': sys.exit(15)
if pathlib.Path(sys.argv[0]).name == 'curl' and os.environ.get('FAIL_HTTPS') == '1': sys.exit(22)
if pathlib.Path(sys.argv[0]).name == 'curl' and 'POST' in args:
    print(os.environ.get('SCAN_WRITE_STATUS', '503'), end='')
if pathlib.Path(sys.argv[0]).name == 'curl' and args[-1].endswith('/version.txt'):
    print(os.environ.get('VERSION_SHA', 'b' * 40))
''')
            fake.chmod(0o755)
        if os.name != "posix":
            fake_flock = self.bin / "flock"
            fake_flock.write_text("#!/usr/bin/env python3\nraise SystemExit(0)\n")
            fake_flock.chmod(0o755)
        self.env = dict(os.environ, WEBSEC_ROOT=str(self.root),
                        EVENTS=str(self.events), RUNNING_SERVICES_FILE=str(self.running_services),
                        PATH=os.pathsep.join((str(self.bin), os.environ["PATH"])))

    def previous(self):
        old = self.root / "releases" / OLD_SHA
        old.mkdir(parents=True)
        (old / "compose.yml").write_text("services: {}\n")
        (self.root / ".release.env").write_text(f"IMAGE_TAG=sha-{OLD_SHA}\nRELEASE_DIR={old}\n")
        self.running_services.write_text("backend\nworker\nzap\n")

    @unittest.skipUnless(os.name == "posix", "POSIX file permissions are required")
    def test_unreadable_release_metadata_is_recovered_from_current(self):
        self.previous()
        old = self.root / "releases" / OLD_SHA
        (self.root / "current").symlink_to(old, target_is_directory=True)
        (self.root / ".release.env").chmod(0)
        result = self.run_deploy()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("recovered it from current", result.stderr)
        self.assertIn(f"sha-{NEW_SHA}", (self.root / ".release.env").read_text())

    def run_deploy(self, sha=NEW_SHA, **overrides):
        self.assertTrue(SCRIPT.exists(), "deploy.sh must implement the deployment contract")
        shutil.copyfile(SCRIPT, self.release / "deploy.sh")
        bash = shutil.which("bash", path=self.env["PATH"]) or "bash"
        return subprocess.run([bash, str(self.release / "deploy.sh"), sha],
                              env=dict(self.env, **overrides), capture_output=True, text=True)

    def calls(self):
        return [json.loads(line) for line in self.events.read_text().splitlines()] if self.events.exists() else []

    def test_invalid_sha_leaves_release_untouched(self):
        self.previous()
        before = (self.root / ".release.env").read_text()
        result = self.run_deploy("../../bad")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / ".release.env").read_text(), before)
        self.assertEqual(self.calls(), [])

    def test_failed_pull_keeps_previous_version(self):
        self.previous()
        before = (self.root / ".release.env").read_text()
        result = self.run_deploy(FAIL_PULL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / ".release.env").read_text(), before)
        self.assertFalse(any("up" in event["args"] for event in self.calls()))

    def test_failed_infrastructure_start_restores_previous_configuration(self):
        self.previous()
        before = (self.root / ".release.env").read_text()
        result = self.run_deploy(FAIL_UP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / ".release.env").read_text(), before)
        starts = [event["tag"] for event in self.calls() if "up" in event["args"]]
        self.assertEqual(starts, [f"sha-{NEW_SHA}",f"sha-{OLD_SHA}"])
        self.assertEqual("caddy", [c for c in self.calls() if "up" in c["args"]][-1]["args"][-1])
        self.assertFalse(any('run' in c['args'] and 'migrate' in c['args'] and '--preflight' not in c['args'] for c in self.calls()))

    def test_failed_https_verification_restores_previous_version(self):
        self.previous()
        result = self.run_deploy(FAIL_HTTPS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"sha-{OLD_SHA}", (self.root / ".release.env").read_text())

    def test_success_keeps_new_version_and_never_deletes_volumes(self):
        self.previous()
        result = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"sha-{NEW_SHA}", (self.root / ".release.env").read_text())
        starts = [event["args"] for event in self.calls() if "up" in event["args"]]
        self.assertEqual(["postgres", "redis"], starts[0][-2:])
        self.assertEqual("caddy", starts[-1][-1])
        stops = [event["args"] for event in self.calls() if "stop" in event["args"]]
        self.assertEqual(["backend", "worker", "zap"], stops[0][-3:])
        for event in self.calls():
            self.assertFalse(set(event["args"]) & {"down", "--volumes", "volume", "prune"})

    def test_open_scan_routes_block_release_activation(self):
        self.previous()
        result = self.run_deploy(SCAN_WRITE_STATUS="404")
        self.assertNotEqual(0, result.returncode)
        self.assertIn(f"sha-{OLD_SHA}", (self.root / ".release.env").read_text())
        self.assertIn("Scan write routes are not blocked", result.stderr)

    def test_fresh_deploy_skips_stop_when_no_app_services_are_running(self):
        result = self.run_deploy()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(any("stop" in event["args"] for event in self.calls()))

    def test_first_failed_deploy_does_not_record_successful_release(self):
        result = self.run_deploy(FAIL_UP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".release.env").exists())

    def test_wrong_public_version_rolls_back(self):
        self.previous()
        result = self.run_deploy(VERSION_SHA="c" * 40)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"sha-{OLD_SHA}", (self.root / ".release.env").read_text())

    def test_failed_migration_never_starts_new_application(self):
        self.previous()
        result = self.run_deploy(FAIL_MIGRATION="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"sha-{OLD_SHA}", (self.root / ".release.env").read_text())
        new_starts = [c for c in self.calls() if 'up' in c['args'] and c['tag'] == f'sha-{NEW_SHA}']
        self.assertEqual(1, len(new_starts))
        self.assertEqual(['postgres', 'redis'], new_starts[0]['args'][-2:])
        self.assertIn('automatic image rollback blocked', result.stderr)
        self.assertFalse(any('up' in c['args'] and c['tag'] == f'sha-{OLD_SHA}' for c in self.calls()))

    def test_application_failure_after_migration_blocks_image_rollback(self):
        self.previous()
        result = self.run_deploy(FAIL_APP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('automatic image rollback blocked', result.stderr)
        old_starts = [c for c in self.calls() if 'up' in c['args'] and c['tag'] == f'sha-{OLD_SHA}']
        self.assertEqual([], old_starts)
        self.assertEqual(['backend', 'worker', 'zap'], self.calls()[-1]['args'][-3:])

    def test_migration_occurs_after_stop_and_before_application_start(self):
        self.previous()
        result = self.run_deploy()
        self.assertEqual(0, result.returncode, result.stderr)
        calls = self.calls()
        stop = next(i for i,c in enumerate(calls) if 'stop' in c['args'])
        migration = next(i for i,c in enumerate(calls) if 'run' in c['args'] and 'migrate' in c['args'] and '--preflight' not in c['args'])
        start = next(i for i,c in enumerate(calls) if 'up' in c['args'] and c['args'][-1] != 'redis')
        self.assertLess(stop, migration)
        self.assertLess(migration, start)

    def test_preflight_failure_keeps_writers_and_previous_revision_untouched(self):
        self.previous()
        before=(self.root/'.release.env').read_text()
        result=self.run_deploy(FAIL_PREFLIGHT='1')
        self.assertNotEqual(0,result.returncode)
        self.assertEqual(before,(self.root/'.release.env').read_text())
        self.assertFalse(any('stop' in event['args'] for event in self.calls()))
        self.assertFalse(any('run' in c['args'] and 'migrate' in c['args'] and '--preflight' not in c['args'] for c in self.calls()))
        self.assertFalse(any('up' in c['args'] for c in self.calls()))

    def test_concurrent_deploy_is_rejected_before_docker(self):
        with open(self.root / ".deploy.lock", "w") as lock:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
