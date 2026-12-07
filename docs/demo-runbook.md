# Local integrated demonstration

This runbook uses a disposable Compose project on the local machine. It binds
the frontend, API, database, Redis, ZAP, Juice Shop, and MailHog to loopback;
it does not publish a public URL. Use screen sharing for an internal review.
Do not attach a public tunnel to this stack.

## Start a version-pinned, isolated stack

Use a clean checkout of the approved commit on `main`. In PowerShell at the
repository root:

```powershell
$Project = "websec-demo-$([guid]::NewGuid().ToString('N').Substring(0,8))"
$env:COMPOSE_PROJECT_NAME = $Project
$env:APP_REVISION = (& 'C:\Program Files\Git\cmd\git.exe' rev-parse HEAD).Trim()
$env:ZAP_HEAP_SIZE = '1536m'
$env:ZAP_MEMORY_LIMIT = '2g'
$secretBytes = New-Object byte[] 64
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($secretBytes)
$env:JWT_SECRET = [Convert]::ToBase64String($secretBytes)

& 'C:\Program Files\Git\cmd\git.exe' status --short --branch
docker compose -f docker-compose.yml -f infra/staging/local-demo.compose.yml config --quiet
docker compose -f docker-compose.yml -f infra/staging/local-demo.compose.yml up -d --build

$servedSha = (Invoke-RestMethod 'http://127.0.0.1:5173/version.txt').Trim()
if ($servedSha -ne $env:APP_REVISION) { throw "Version mismatch: expected $env:APP_REVISION, served $servedSha" }
"Approved SHA and served SHA: $servedSha"
```

The overlay requires an explicit random `JWT_SECRET`, keeps the development
bypass disabled, removes host port mappings from PostgreSQL, Redis, ZAP,
Juice Shop, and MailHog, and binds only the API and frontend to `127.0.0.1`.
The API accepts browser requests only from the overlay's loopback UI origin.
The 2 GiB ZAP memory limit gives the full real scan enough headroom.
`APP_REVISION` is baked into the frontend's `/version.txt`. The random secret
is held in the current PowerShell process and is not written to the repository.

## Run the UI demonstration

In a second PowerShell terminal at the same checkout, start the controlled
proof fixture:

```powershell
node qa/demo-fixture.mjs
```

The helper serves only `https://host.docker.internal`. Register a disposable
account in `http://127.0.0.1:5173/registrar`, open **Nova varredura**, and
submit that fixed target. Paste the displayed verification challenge into the
fixture terminal; input is hidden and the helper does not print or persist the
token. Return to the browser and select **Já verifiquei, iniciar varredura**.

Show the queued and running states, wait for **Concluída**, and review the
findings. In **Relatório PDF**, request generation if the UI has not already
done so, wait for **PDF pronto para download**, and download the report. The
browser E2E test also records a sanitized result JSON with the scan ID, states,
served commit, and PDF signature check. It never stores account credentials or
the ownership token.

For repeatable automated execution of the same visible journey, use the
Playwright procedure in [`qa/README.md`](../qa/README.md). Its target remains
the local fixture; it cannot be changed through an argument or environment
variable.

## Clean up and record evidence

Press Ctrl+C in the fixture terminal. Then, in the Compose terminal, verify the
project name before removing its containers and temporary volumes:

```powershell
if ($Project -notlike 'websec-demo-*') { throw 'Unexpected Compose project name' }
docker compose -p $Project -f docker-compose.yml -f infra/staging/local-demo.compose.yml down -v --remove-orphans
Remove-Item Env:JWT_SECRET
Remove-Item Env:APP_REVISION
Remove-Item Env:ZAP_HEAP_SIZE
Remove-Item Env:ZAP_MEMORY_LIMIT
Remove-Item Env:COMPOSE_PROJECT_NAME
```

Record the UTC time, approved SHA, `/version.txt` value, scan ID, observed
states, PDF result, and sanitized E2E artifact in the status report. The unique
Compose project name ensures cleanup removes only this demonstration's
database and report volumes. Never use `down -v` against another project.
