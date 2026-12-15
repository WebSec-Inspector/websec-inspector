import React from 'react';
import { afterEach, beforeEach, expect, test } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import MockAdapter from 'axios-mock-adapter';
import { api } from '../../src/services/api';
import AiAnalysisPanel from '../../src/components/AiAnalysisPanel';

let http: MockAdapter;

beforeEach(() => {
  http = new MockAdapter(api, { onNoMatch: 'throwException' });
});

afterEach(() => http.restore());

test('discloses the provider data sent and renders the generated analysis as text', async () => {
  http.onGet('/ai/capability').reply(200, { available: true, provider: 'GROQ', model: 'qwen/qwen3.8-27b' });
  http.onPost('/scans/42/ai-analysis').reply(200, {
    scanId: 42, provider: 'GROQ', model: 'qwen/qwen3.8-27b', generatedAt: '2026-12-15T12:00:00Z',
    analyzedFindings: 2, omittedFindings: 0, analysis: '<script>alert(1)</script>\nRevisar cabeçalhos.',
  });

  render(<AiAnalysisPanel scanId={42} />);
  expect(await screen.findByRole('button', { name: 'Gerar análise dos achados' })).toBeVisible();
  expect(screen.getByText(/URL afetada, parâmetro, evidência e score não são enviados/)).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Gerar análise dos achados' }));

  const output = await screen.findByText((_, element) =>
    element?.textContent?.replace(/\s/g, '') === '<script>alert(1)</script>Revisarcabeçalhos.');
  expect(output).toBeVisible();
  expect(output.querySelector('script')).toBeNull();
  expect(await screen.findByText(/2 achados analisados/)).toBeVisible();
});

test('keeps the action unavailable when the AI service is disabled', async () => {
  http.onGet('/ai/capability').reply(200, { available: false, provider: 'GROQ', model: 'qwen/qwen3.8-27b' });
  render(<AiAnalysisPanel scanId={42} />);

  expect(await screen.findByText('O assistente não está habilitado neste ambiente. Peça ao administrador para ativá-lo.')).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Gerar análise dos achados' })).not.toBeInTheDocument();
});

test('shows the free-tier quota response and permits a later retry', async () => {
  http.onGet('/ai/capability').reply(200, { available: true, provider: 'GROQ', model: 'qwen/qwen3.8-27b' });
  http.onPost('/scans/42/ai-analysis').replyOnce(429, { code: 'AI_RATE_LIMITED', error: 'limit' });
  http.onPost('/scans/42/ai-analysis').reply(200, {
    scanId: 42, provider: 'GROQ', model: 'qwen/qwen3.8-27b', generatedAt: '2026-12-15T12:00:00Z',
    analyzedFindings: 1, omittedFindings: 0, analysis: 'Resumo de teste.',
  });
  render(<AiAnalysisPanel scanId={42} />);

  const button = await screen.findByRole('button', { name: 'Gerar análise dos achados' });
  fireEvent.click(button);
  expect(await screen.findByText('A cota gratuita foi atingida. Tente novamente mais tarde.')).toBeVisible();
  fireEvent.click(button);
  expect(await screen.findByText('Resumo de teste.')).toBeVisible();
});
