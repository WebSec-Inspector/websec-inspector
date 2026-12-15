// Opt-in: executa ZAP apenas contra o fixture local, nunca contra um alvo configurável.
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { randomUUID, createHash } from 'node:crypto';
import { simpleParser } from 'mailparser';
import pg from 'pg';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { startFixture } from './fixture-server.mjs';

assert.equal(process.env.QA_ALLOW_ACTIVE_LOCAL_SCAN, '1', 'Use QA_ALLOW_ACTIVE_LOCAL_SCAN=1 para testar exclusivamente o fixture local');
const api = process.env.QA_API_URL || 'http://127.0.0.1:5173/api';
const evidence = { at: new Date().toISOString(), target: 'host.docker.internal', stages: [], limits: [], flow: 'local' };
let fixture;

async function request(method, path, body, token) {
  const response = await fetch(`${api}${path}`, {
    method,
    signal: AbortSignal.timeout(30000),
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const text = await response.text();
  let data;
  try { data = JSON.parse(text); } catch { data = text; }
  return { status: response.status, data };
}
try {
  fixture = await startFixture({
    delayMs: Number(process.env.QA_FIXTURE_DELAY_MS || 0),
    links: Number(process.env.QA_FIXTURE_LINKS || 24),
  });
  evidence.target = fixture.targetUrl;
  evidence.stages.push({ stage: 'fixture', status: 'PASS', ports: [80, 443], delayMs: Number(process.env.QA_FIXTURE_DELAY_MS || 0) });

  const credentials = process.env.QA_CREDENTIALS_FILE
    ? JSON.parse(await readFile(process.env.QA_CREDENTIALS_FILE, 'utf8'))
    : { name: 'QA flow 52', email: `qa52-flow-${randomUUID()}@example.invalid`, password: `QA-${randomUUID()}!` };
  const auth = await request('POST', process.env.QA_CREDENTIALS_FILE ? '/auth/login' : '/auth/register', credentials);
  assert.equal(auth.status, 200);
  const token = auth.data.token;
  evidence.stages.push({ stage: 'auth', status: 'PASS', account: credentials.email });

  const challenge = await request('POST', '/verification-challenges', {}, token);
  assert.equal(challenge.status, 200);
  assert.match(challenge.data.token, /^websec-verify-/);
  const currentChallenge = await request('GET', '/verification-challenges/current', undefined, token);
  assert.equal(currentChallenge.status, 200);
  assert.equal(currentChallenge.data.token, challenge.data.token);
  evidence.stages.push({ stage: 'pre-generated-token', status: 'PASS', challengeId: challenge.data.id });

  const created = await request('POST', '/scans', {
    url: fixture.targetUrl,
    verificationChallengeId: challenge.data.id,
  }, token);
  assert.equal(created.status, 200, `Falha ao submeter o scan: ${JSON.stringify(created.data)}`);
  assert.equal(created.data.status, 'PENDING_VERIFICATION');
  evidence.scanId = created.data.id;
  evidence.stages.push({ stage: 'submit', status: 'PASS', scanId: created.data.id, scanStatus: created.data.status });

  const pending = await request('POST', `/scans/${evidence.scanId}/confirm-verification`, undefined, token);
  assert.equal(pending.status, 409);
  assert.equal(pending.data.code, 'VERIFICATION_PENDING');
  evidence.stages.push({ stage: 'unverified', status: 'PASS', httpStatus: pending.status, code: pending.data.code });

  // Publish the same pre-generated value after the pending proof check.
  fixture.setToken(challenge.data.token);
  const confirmed = await request('POST', `/scans/${evidence.scanId}/confirm-verification`, undefined, token);
  assert.equal(confirmed.status, 200);
  assert.ok(['QUEUED', 'RUNNING'].includes(confirmed.data.status), `Estado inesperado após confirmação: ${confirmed.data.status}`);
  evidence.stages.push({ stage: 'verification', status: 'PASS', scanStatus: confirmed.data.status });

  const duplicate = await request('POST', `/scans/${evidence.scanId}/confirm-verification`, undefined, token);
  assert.ok([200, 409].includes(duplicate.status));
  if (duplicate.status === 200) assert.ok(['QUEUED', 'RUNNING'].includes(duplicate.data.status));
  if (duplicate.status === 409) assert.equal(duplicate.data.code, 'SCAN_STATE_CHANGED');
  evidence.stages.push({ stage: 'idempotent-confirmation', status: 'PASS', httpStatus: duplicate.status });

  const cancelled = await request('POST', '/scans', { url: fixture.targetUrl }, token);
  assert.equal(cancelled.status, 200);
  const cancellation = await request('POST', `/scans/${cancelled.data.id}/cancel-verification`, undefined, token);
  assert.equal(cancellation.status, 200);
  assert.equal(cancellation.data.status, 'CANCELLED');
  const lateConfirmation = await request('POST', `/scans/${cancelled.data.id}/confirm-verification`, undefined, token);
  assert.equal(lateConfirmation.status, 200);
  assert.equal(lateConfirmation.data.status, 'CANCELLED');
  evidence.stages.push({ stage: 'cancel-verification', status: 'PASS', scanId: cancelled.data.id, lateConfirmation: lateConfirmation.data.status });

  const otherCredentials = { name: 'QA flow 52 other', email: `qa52-other-${randomUUID()}@example.invalid`, password: `QA-${randomUUID()}!` };
  const otherAuth = await request('POST', '/auth/register', otherCredentials);
  assert.equal(otherAuth.status, 200);
  const forbiddenRead = await request('GET', `/scans/${evidence.scanId}`, undefined, otherAuth.data.token);
  assert.ok([403, 404].includes(forbiddenRead.status));
  const forbiddenCancel = await request('POST', `/scans/${cancelled.data.id}/cancel-verification`, undefined, otherAuth.data.token);
  assert.ok([403, 404].includes(forbiddenCancel.status));
  evidence.stages.push({ stage: 'authorization-negative', status: 'PASS', readStatus: forbiddenRead.status, cancelStatus: forbiddenCancel.status });

  // Keep the end-to-end deadline above the worker's default 15-minute ZAP budget.
  const deadline = Date.now() + Number(process.env.QA_SCAN_TIMEOUT_MS || 960000);
  let current;
  let previous;
  while (Date.now() < deadline) {
    current = await request('GET', `/scans/${evidence.scanId}`, undefined, token);
    assert.equal(current.status, 200);
    if (current.data.status !== previous) {
      const observed = { stage: 'processing', status: 'OBSERVED', scanStatus: current.data.status, at: new Date().toISOString() };
      const observedFailureCode = current.data.failureCode ?? current.data.failure_code;
      if (observedFailureCode) observed.failureCode = observedFailureCode;
      evidence.stages.push(observed);
      previous = current.data.status;
      console.log(`Scan ${evidence.scanId}: ${previous}`);
    }
    if (['COMPLETED', 'FAILED'].includes(current.data.status)) break;
    await new Promise(resolveDelay => setTimeout(resolveDelay, 3000));
  }
  const failureCode = current?.data?.failureCode ?? current?.data?.failure_code ?? null;
  if (failureCode) evidence.failureCode = failureCode;
  assert.equal(current?.data.status, 'COMPLETED', `Processamento não concluiu: ${current?.data.status}${failureCode ? ` (${failureCode})` : ''}`);
  evidence.stages.push({ stage: 'result', status: 'PASS', findings: current.data.findings.length });

  let domainId = current.data.domainId;
  if (!Number.isInteger(domainId) && process.env.QA_TEST_DATABASE === '1') {
    const db = new pg.Client({ host: 'localhost', port: 5432, database: 'websec', user: 'websec', password: process.env.QA_DB_PASSWORD || 'websec', connectionTimeoutMillis: 5000 });
    try {
      await db.connect();
      await db.query('BEGIN READ ONLY');
      const row = await db.query('SELECT s.domain_id FROM scans s JOIN domains d ON d.id=s.domain_id JOIN users u ON u.id=d.user_id WHERE s.id=$1 AND u.email=$2', [evidence.scanId, credentials.email]);
      domainId = Number(row.rows[0]?.domain_id);
      evidence.stages.push({ stage: 'domainId-contract', status: 'FAIL', reason: 'domainId ausente na API; obtido por consulta somente leitura ao banco do próprio fixture QA.', domainId });
    } finally { await db.end(); }
  }
  assert.ok(Number.isInteger(domainId), 'A API integrada precisa retornar domainId para o histórico');
  const history = await request('GET', `/scans/domain/${domainId}/history`, undefined, token);
  assert.equal(history.status, 200);
  assert.ok(history.data.some(scan => scan.id === evidence.scanId));
  evidence.stages.push({ stage: 'history', status: 'PASS', count: history.data.length });

  const reportRequest = await request('POST', `/scans/${evidence.scanId}/report`, {}, token);
  assert.equal(reportRequest.status, 202);
  let report;
  const reportDeadline = Date.now() + 60000;
  while (Date.now() < reportDeadline) {
    const response = await request('GET', `/scans/${evidence.scanId}/report`, undefined, token);
    assert.equal(response.status, 200);
    report = response.data;
    if (['READY', 'FAILED', 'MISSING'].includes(report.status)) break;
    await new Promise(resolveDelay => setTimeout(resolveDelay, 1000));
  }
  assert.equal(report?.status, 'READY', `PDF não ficou disponível: ${report?.status}`);
  const downloaded = await fetch(`${api}/scans/${evidence.scanId}/report/download`, {
    headers: { Authorization: `Bearer ${token}` },
    signal: AbortSignal.timeout(30000),
  });
  assert.equal(downloaded.status, 200);
  const pdfBytes = Buffer.from(await downloaded.arrayBuffer());
  assert.equal(pdfBytes.subarray(0, 5).toString(), '%PDF-');
  evidence.stages.push({ stage: 'report-download', status: 'PASS', pdfBytes: pdfBytes.length, pdfSha256: createHash('sha256').update(pdfBytes).digest('hex') });

  if (process.env.QA_EXPECT_EMAIL === '1') {
    let reportMessage;
    let parsedReport;
    const emailDeadline = Date.now() + 30000;
    while (Date.now() < emailDeadline) {
      const mail = await fetch('http://127.0.0.1:8025/api/v2/messages?limit=100', { signal: AbortSignal.timeout(5000) }).then(response => response.json());
      for (const candidate of mail.items || []) {
        const raw = await fetch(`http://127.0.0.1:8025/api/v1/messages/${encodeURIComponent(candidate.ID)}/download`, { signal: AbortSignal.timeout(5000) }).then(response => response.text());
        const parsed = await simpleParser(raw);
        if (parsed.subject?.includes(`#${evidence.scanId}`)) { reportMessage = candidate; parsedReport = parsed; break; }
      }
      if (reportMessage) break;
      await new Promise(resolveDelay => setTimeout(resolveDelay, 1000));
    }
    assert.ok(reportMessage, 'Relatório não chegou ao MailHog');
    const attachment = parsedReport.attachments.find(item => item.contentType === 'application/pdf');
    assert.ok(attachment, 'E-mail não contém anexo PDF');
    assert.equal(attachment.content.subarray(0, 5).toString(), '%PDF-');
    assert.equal(parsedReport.to?.text, credentials.email, 'Relatório foi entregue ao proprietário errado');
    evidence.stages.push({ stage: 'report-mailhog', status: 'PASS', messageId: reportMessage.ID, subject: parsedReport.subject, pdfBytes: attachment.content.length, recipients: parsedReport.to?.text });
  }

  evidence.outcome = evidence.stages.some(stage => ['BLOCKED', 'FAIL'].includes(stage.status)) ? 'PARTIAL' : 'PASS';
  if (evidence.outcome !== 'PASS') process.exitCode = 1;
} catch (error) {
  evidence.outcome = 'FAIL';
  evidence.error = error.message;
  process.exitCode = 1;
  console.error(error.message);
} finally {
  if (fixture) await fixture.close();
  evidence.fixtureRequests = fixture?.getRequests?.() ?? 0;
  const dir = resolve(process.env.QA_ARTIFACT_DIR || 'qa/artifacts/local-flow-current');
  await mkdir(dir, { recursive: true });
  await writeFile(resolve(dir, 'results.json'), JSON.stringify(evidence, null, 2));
  console.log(`Evidências: ${dir}`);
}
