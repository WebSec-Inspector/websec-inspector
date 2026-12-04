// Opt-in: only the local QA fixture may be scanned. This flow intentionally
// kills the worker while a real ZAP scan is RUNNING and verifies recovery.
import { mkdir, writeFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import pg from 'pg';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { startFixture } from './fixture-server.mjs';

assert.equal(process.env.QA_ALLOW_ACTIVE_LOCAL_SCAN, '1', 'Use QA_ALLOW_ACTIVE_LOCAL_SCAN=1 para executar somente o fixture local');
const exec = promisify(execFile);
const api = process.env.QA_API_URL || 'http://localhost:8080/api';
const evidence = { at: new Date().toISOString(), target: 'host.docker.internal', stages: [], flow: 'worker-recovery' };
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

async function compose(...args) {
  return exec('docker', ['compose', ...args], { timeout: 30000, maxBuffer: 2 * 1024 * 1024 });
}

async function databaseEvidence(scanId, email) {
  const db = new pg.Client({
    host: 'localhost',
    port: 5432,
    database: 'websec',
    user: 'websec',
    password: process.env.QA_DB_PASSWORD || 'websec',
    connectionTimeoutMillis: 5000,
  });
  try {
    await db.connect();
    await db.query('BEGIN READ ONLY');
    const result = await db.query(`
      SELECT s.status, s.attempt_count, count(f.id)::int AS findings
      FROM scans s
      JOIN domains d ON d.id=s.domain_id
      JOIN users u ON u.id=d.user_id
      LEFT JOIN findings f ON f.scan_id=s.id
      WHERE s.id=$1 AND u.email=$2
      GROUP BY s.id`, [scanId, email]);
    return result.rows[0];
  } finally {
    await db.end();
  }
}

try {
  fixture = await startFixture({
    delayMs: Number(process.env.QA_RECOVERY_DELAY_MS || 250),
    links: Number(process.env.QA_RECOVERY_LINKS || 60),
  });
  evidence.target = fixture.targetUrl;
  evidence.stages.push({ stage: 'fixture', status: 'PASS', delayMs: Number(process.env.QA_RECOVERY_DELAY_MS || 250) });

  const credentials = { name: 'QA worker recovery', email: `qa70-${randomUUID()}@example.invalid`, password: `QA-${randomUUID()}!` };
  const auth = await request('POST', '/auth/register', credentials);
  assert.equal(auth.status, 200);
  const token = auth.data.token;
  const challenge = await request('POST', '/verification-challenges', {}, token);
  assert.equal(challenge.status, 200);
  fixture.setToken(challenge.data.token);
  const created = await request('POST', '/scans', { url: fixture.targetUrl, verificationChallengeId: challenge.data.id }, token);
  assert.equal(created.status, 200);
  const scanId = created.data.id;
  const queued = await request('POST', `/scans/${scanId}/confirm-verification`, undefined, token);
  assert.equal(queued.status, 200);
  assert.ok(['QUEUED', 'RUNNING'].includes(queued.data.status), `Estado inesperado após confirmação: ${queued.data.status}`);

  const runningDeadline = Date.now() + Number(process.env.QA_RECOVERY_START_TIMEOUT_MS || 120000);
  let current;
  while (Date.now() < runningDeadline) {
    current = await request('GET', `/scans/${scanId}`, undefined, token);
    assert.equal(current.status, 200);
    evidence.stages.push({ stage: 'observe', status: 'OBSERVED', scanStatus: current.data.status, at: new Date().toISOString() });
    if (current.data.status === 'RUNNING') break;
    if (['COMPLETED', 'FAILED', 'CANCELLED'].includes(current.data.status)) break;
    await new Promise(resolveDelay => setTimeout(resolveDelay, 1000));
  }
  assert.equal(current?.data.status, 'RUNNING', `O worker não foi interrompido durante RUNNING: ${current?.data.status}`);

  await compose('kill', 'worker');
  evidence.stages.push({ stage: 'worker-killed', status: 'PASS', scanId });
  await compose('up', '-d', 'worker');
  evidence.stages.push({ stage: 'worker-restarted', status: 'PASS' });

  const recoveryDeadline = Date.now() + Number(process.env.QA_RECOVERY_TIMEOUT_MS || 240000);
  let recovered;
  while (Date.now() < recoveryDeadline) {
    recovered = await request('GET', `/scans/${scanId}`, undefined, token);
    assert.equal(recovered.status, 200);
    if (['COMPLETED', 'FAILED', 'CANCELLED'].includes(recovered.data.status)) break;
    await new Promise(resolveDelay => setTimeout(resolveDelay, 2000));
  }
  assert.equal(recovered?.data.status, 'COMPLETED', `O scan não foi recuperado: ${recovered?.data.status}`);
  const db = await databaseEvidence(scanId, credentials.email);
  assert.equal(db.status, 'COMPLETED');
  assert.ok(Number(db.attempt_count) >= 2, `attempt_count esperado >= 2, recebido ${db.attempt_count}`);
  assert.equal(Number(db.findings), recovered.data.findingsCount);
  evidence.stages.push({ stage: 'recovered', status: 'PASS', scanId, attemptCount: Number(db.attempt_count), findings: Number(db.findings) });

  const repeated = await request('GET', `/scans/${scanId}`, undefined, token);
  assert.equal(repeated.status, 200);
  assert.equal(repeated.data.findingsCount, recovered.data.findingsCount);
  evidence.stages.push({ stage: 'idempotent-result', status: 'PASS', findings: repeated.data.findingsCount });
  evidence.outcome = 'PASS';
} catch (error) {
  evidence.outcome = 'FAIL';
  evidence.error = error.message;
  process.exitCode = 1;
  console.error(error.message);
} finally {
  if (fixture) await fixture.close();
  evidence.fixtureRequests = fixture?.getRequests?.() ?? 0;
  const dir = resolve(process.env.QA_ARTIFACT_DIR || 'qa/artifacts/recovery-current');
  await mkdir(dir, { recursive: true });
  await writeFile(resolve(dir, 'results.json'), JSON.stringify(evidence, null, 2));
  console.log(`Evidências: ${dir}`);
}
