"""Deploy the current main revision after GitHub authorizes it for production."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REPO = 'WebSec-Inspector/websec-inspector'
API = f'https://api.github.com/repos/{REPO}'
GATE = 'CD - Authorize VM pull'
RELEASE_FILES = ('compose.yml', 'Caddyfile', 'deploy.sh', 'backup.sh')


def download(url):
    request = Request(url, headers={'User-Agent': 'WebSec-Inspector-production'})
    with urlopen(request, timeout=20) as response:
        data = response.read(1_048_577)
    if len(data) > 1_048_576:
        raise RuntimeError('Release response exceeded 1 MiB')
    return data


def get_json(url):
    return json.loads(download(url))


def main_revision():
    revision = get_json(f'{API}/git/ref/heads/main')['object']['sha']
    if not re.fullmatch(r'[a-f0-9]{40}', revision):
        raise RuntimeError('Invalid main revision from GitHub')
    return revision


def authorized(revision):
    query = urlencode({'branch': 'main', 'head_sha': revision, 'status': 'success', 'per_page': 5})
    runs = get_json(f'{API}/actions/workflows/ci-cd.yml/runs?{query}')['workflow_runs']
    for run in runs:
        if (run['head_sha'] != revision or run['head_branch'] != 'main'
                or run['conclusion'] != 'success' or run['event'] not in {'push', 'workflow_dispatch'}
                or run['head_repository']['full_name'].casefold() != REPO.casefold()):
            continue
        jobs = get_json(f"{API}/actions/runs/{int(run['id'])}/jobs?per_page=100")['jobs']
        if any(job['name'] == GATE and job['conclusion'] == 'success' for job in jobs):
            return True
    return False


def poll(root):
    # First-time adoption must be done by an operator, with a verified backup
    # and correct metadata for the volumes already on the VM.
    if not (root / '.env').is_file() or not (root / '.release.env').is_file():
        raise RuntimeError('Initialize and verify the existing production release before enabling VM pull')
    metadata = (root / '.release.env').read_text().splitlines()
    attempt = root / '.pull-attempt'
    revision = main_revision()
    if f'IMAGE_TAG=sha-{revision}' in metadata or (attempt.exists() and attempt.read_text().strip() == revision):
        return
    if not authorized(revision):
        return

    releases = root / 'releases'
    releases.mkdir(exist_ok=True)
    release = releases / revision
    source = f'https://raw.githubusercontent.com/{REPO}/{revision}/infra/production'
    with tempfile.TemporaryDirectory(prefix='.pull-', dir=releases) as incoming:
        prepared = Path(incoming) / 'release'
        prepared.mkdir()
        for name in RELEASE_FILES:
            (prepared / name).write_bytes(download(f'{source}/{name}'))
        if release.exists():
            if any((release / name).read_bytes() != (prepared / name).read_bytes() for name in RELEASE_FILES):
                raise RuntimeError('Existing release files differ from the authorized revision')
        else:
            prepared.rename(release)

    if main_revision() != revision:
        return
    # A failed deployment may have applied a migration. Repeating the same
    # revision requires operator inspection instead of retrying on every tick.
    pending_attempt = root / '.pull-attempt.new'
    pending_attempt.write_text(f'{revision}\n')
    pending_attempt.replace(attempt)
    print(f'Deploying authorized revision {revision}', flush=True)
    subprocess.run(['bash', str(release / 'deploy.sh'), revision],
                   env={**os.environ, 'WEBSEC_ROOT': str(root)}, check=True)


if __name__ == '__main__':
    os.umask(0o077)
    root = Path(os.environ.get('WEBSEC_ROOT', '/opt/websec-inspector'))
    with (root / '.pull.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(0)
        poll(root)
