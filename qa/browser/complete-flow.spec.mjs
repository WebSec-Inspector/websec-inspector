import { test, expect } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { startFixture } from '../fixture-server.mjs';

const TARGET = 'https://host.docker.internal';
const ARTIFACT_DIR = fileURLToPath(new URL('../artifacts/browser-e2e/', import.meta.url));

test('browser completes registration, verified scan, and PDF download', async ({ page }) => {
  test.setTimeout(30 * 60 * 1000);
  const evidence = {
    at: new Date().toISOString(),
    workflowCommitSha: process.env.GITHUB_SHA || 'local',
    target: TARGET,
    stages: [],
    observedStatuses: [],
  };
  let fixture;
  let stage = 'fixture';

  try {
    fixture = await startFixture();
    evidence.stages.push({ stage, outcome: 'PASS' });

    stage = 'registration-ui';
    await page.goto('/registrar');
    const email = `browser-e2e-${randomUUID()}@example.invalid`;
    const password = `E2E-${randomUUID()}!`;
    await page.locator('#register-name').fill('WebSec Browser E2E');
    await page.locator('#register-email').fill(email);
    await page.locator('#register-password').fill(password);
    await page.locator('#register-confirmation').fill(password);
    const registrationResponsePromise = page.waitForResponse(response =>
      response.request().method() === 'POST' && /register/i.test(new URL(response.url()).pathname),
      { timeout: 15_000 },
    );
    await page.getByRole('button', { name: /Cadastrar/ }).click();
    let registrationResponse;
    try {
      registrationResponse = await registrationResponsePromise;
    } catch {
      const invalidFieldCount = await page.locator('input[aria-invalid="true"]').count();
      const alertVisible = await page.getByRole('alert').isVisible().catch(() => false);
      const browserSecurity = await page.evaluate(() => ({
        secureContext: window.isSecureContext,
        webLocks: Boolean(navigator.locks),
      }));
      const alertText = alertVisible ? await page.getByRole('alert').innerText() : '';
      const alertCategory = alertText.includes('navegador atualizado')
        ? 'SESSION_ENVIRONMENT'
        : alertText.includes('conectar ao servidor')
          ? 'NETWORK'
          : alertVisible ? 'APPLICATION' : 'NONE';
      throw new Error(`Registration form submitted without an API response (invalidFields=${invalidFieldCount}, alertCategory=${alertCategory}, secureContext=${browserSecurity.secureContext}, webLocks=${browserSecurity.webLocks})`);
    }
    if (!registrationResponse.ok()) {
      throw new Error('Registration failed with HTTP ' + registrationResponse.status());
    }
    await expect(page).toHaveURL(/\/$/);
    evidence.stages.push({ stage, outcome: 'PASS' });

    stage = 'submit-target-ui';
    await page.getByRole('link', { name: 'Nova varredura', exact: true }).first().click();
    await expect(page).toHaveURL(/\/scans\/novo$/);
    await page.getByPlaceholder('meusite.com.br ou https://meusite.com.br').fill(TARGET);
    await page.getByRole('button', { name: 'Continuar' }).click();

    const tokenBlock = page.locator('code').filter({ hasText: /^websec-verify-/ }).first();
    await expect(tokenBlock).toBeVisible();
    const token = (await tokenBlock.innerText()).trim();
    if (!/^websec-verify-[A-Za-z0-9_-]+$/.test(token)) {
      throw new Error('Verification challenge has an unexpected format');
    }
    fixture.setToken(token);
    evidence.stages.push({ stage, outcome: 'PASS' });

    stage = 'verification-ui';
    await page.getByRole('button', { name: 'Já verifiquei, iniciar varredura' }).click();
    await expect(page).toHaveURL(/\/scans\/\d+$/);
    const scanIdMatch = page.url().match(/\/scans\/(\d+)$/);
    expect(scanIdMatch).not.toBeNull();
    evidence.scanId = Number(scanIdMatch[1]);
    evidence.stages.push({ stage, outcome: 'PASS', scanId: evidence.scanId });

    stage = 'scan-processing-ui';
    const badge = page.locator('.scan-status');
    const scanTimeoutMs = Number(process.env.QA_SCAN_TIMEOUT_MS || 240_000);
    const deadline = Date.now() + scanTimeoutMs;
    while (Date.now() < deadline) {
      await expect(badge).toBeVisible();
      const status = (await badge.innerText()).trim();
      if (!evidence.observedStatuses.includes(status)) evidence.observedStatuses.push(status);
      if (status === 'Concluída') break;
      if (status === 'Falhou' || !['Aguardando verificação', 'Na fila', 'Em execução'].includes(status)) {
        throw new Error(`Estado terminal ou inesperado da varredura: ${status}`);
      }
      await page.waitForTimeout(2000);
    }
    await expect(badge).toHaveText('Concluída', { timeout: 1000 });
    evidence.stages.push({ stage, outcome: 'PASS', finalStatus: 'COMPLETED' });

    stage = 'pdf-ui';
    const report = page.getByRole('region', { name: 'Relatório PDF' });
    const initialReportStatus = await report.innerText();
    if (initialReportStatus.includes('O PDF ainda não foi solicitado.')) {
      await report.getByRole('button', { name: 'Gerar PDF' }).click();
    }
    await expect(report).toContainText('PDF pronto para download.', { timeout: 180_000 });
    evidence.stages.push({ stage, outcome: 'PASS', finalStatus: 'READY' });

    stage = 'pdf-download-ui';
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      report.getByRole('button', { name: 'Baixar PDF' }).click(),
    ]);
    const filename = download.suggestedFilename();
    expect(filename).toMatch(/^websec-scan-\d+\.pdf$/);
    const downloadedPath = await download.path();
    expect(downloadedPath).not.toBeNull();
    const pdf = await readFile(downloadedPath);
    expect(pdf.subarray(0, 5).toString()).toBe('%PDF-');
    evidence.pdf = { filename, bytes: pdf.length, signatureValid: true };
    evidence.stages.push({ stage, outcome: 'PASS' });
    evidence.outcome = 'PASS';
  } catch (error) {
    evidence.outcome = 'FAIL';
    // Playwright errors may contain page text. Keep artifacts intentionally
    // limited to stage and error class so tokens and credentials cannot leak.
    evidence.failure = { stage, errorType: error?.name || 'Error' };
    throw error;
  } finally {
    if (fixture) {
      await fixture.close();
      evidence.fixtureRequests = fixture.getRequests();
    }
    await mkdir(ARTIFACT_DIR, { recursive: true });
    await writeFile(new URL('../artifacts/browser-e2e/results.json', import.meta.url), `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o644 });
  }
});
