import React from 'react';
import { afterEach, beforeEach, expect, test } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import MockAdapter from 'axios-mock-adapter';
import { api, Finding } from '../../src/services/api';
import ScanFindings from '../../src/components/ScanFindings';

let http: MockAdapter;
const finding: Finding = {
  id: 1, title: 'Cabeçalho', owaspCategory: 'OWASP Top 10 2021 A05: Security Misconfiguration', description: 'Cabeçalho ausente',
  cvssScore: 5.5, severity: 'MEDIUM', recommendation: 'Configurar',
  confidence: 'High', affectedUrl: 'https://example.invalid', affectedParameter: 'q',
  evidence: '<strong>exemplo</strong>\nsegunda linha', cweId: '16', wascId: null,
  technicalReference: 'javascript:alert(1)', executionTimestamp: '2026-10-21T12:01:00Z',
};

beforeEach(() => {
  http = new MockAdapter(api, { onNoMatch: 'throwException' });
  http.onGet(/^\/findings\/\d+\/cvss$/).reply(200, { canAssess: false, assessment: null, history: [] });
});
afterEach(() => http.restore());

function panelFor(button: HTMLElement) {
  return document.getElementById(button.getAttribute('aria-controls')!)!;
}

test('mostra só o resumo inicial e alterna o painel associado', async () => {
  render(<ScanFindings findings={[finding]} />);
  const button = screen.getByRole('button', { name: 'Detalhes de Cabeçalho' });
  const panel = panelFor(button);
  expect(screen.getByText('Categoria OWASP: OWASP Top 10 2021 A05: Security Misconfiguration')).toBeVisible();
  expect(screen.getByText('Score aproximado ZAP: 5.5')).toBeVisible();
  expect(screen.getByText('URL afetada: https://example.invalid')).toBeVisible();
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(panel).not.toBeVisible();

  fireEvent.click(button);
  expect(button).toHaveAttribute('aria-expanded', 'true');
  expect(within(panel).getByText('Cabeçalho ausente')).toBeVisible();
  expect(within(panel).getByText(new Date(finding.executionTimestamp!).toLocaleString('pt-BR'))).toBeVisible();
  expect(await screen.findByText(/CVSS ainda não avaliado/)).toBeVisible();

  fireEvent.click(button);
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(panel).not.toBeVisible();
});

test('dois cartões abrem simultaneamente e fecham de forma independente', async () => {
  render(<ScanFindings findings={[finding, { ...finding, id: 2, title: 'Segundo' }]} />);
  const first = screen.getByRole('button', { name: 'Detalhes de Cabeçalho' });
  const second = screen.getByRole('button', { name: 'Detalhes de Segundo' });
  expect(panelFor(first).id).not.toBe(panelFor(second).id);
  fireEvent.click(first);
  fireEvent.click(second);
  expect(panelFor(first)).toBeVisible();
  expect(panelFor(second)).toBeVisible();
  expect(await screen.findAllByText(/CVSS ainda não avaliado/)).toHaveLength(2);

  fireEvent.click(first);
  expect(panelFor(first)).not.toBeVisible();
  expect(second).toHaveAttribute('aria-expanded', 'true');
  expect(panelFor(second)).toBeVisible();
});

test('usa botão nativo tabulável e aceita o clique de ativação por teclado', async () => {
  render(<ScanFindings findings={[finding]} />);
  const button = screen.getByRole('button', { name: 'Detalhes de Cabeçalho' });
  expect(button).toBeInstanceOf(HTMLButtonElement);
  expect(button.tabIndex).toBe(0);
  button.focus();
  expect(button).toHaveFocus();

  fireEvent.click(button, { detail: 0 });
  expect(button).toHaveAttribute('aria-expanded', 'true');
  expect(await screen.findByText(/CVSS ainda não avaliado/)).toBeVisible();
  fireEvent.click(button, { detail: 0 });
  expect(button).toHaveAttribute('aria-expanded', 'false');
  expect(button).toHaveFocus();
});

test('omite campos ausentes ou em branco e mostra os escores zero', async () => {
  http.resetHandlers();
  http.onGet('/findings/1/cvss').reply(200, {
    canAssess: false, history: [],
    assessment: {
      version: '4.0', nomenclature: 'CVSS-B', score: 0, severity: 'NONE',
      vector: 'CVSS:4.0/AV:N/AC:L/AT:N/PR:N/UI:N/VC:N/VI:N/VA:N/SC:N/SI:N/SA:N',
      assessedAt: '2026-10-21T12:01:00Z', justification: 'Sem impacto', assessorName: 'Avaliador', revision: 1,
    },
  });
  render(<ScanFindings findings={[{
    ...finding, cvssScore: 0, owaspCategory: 'CWE-16', description: '   ', recommendation: null,
    affectedUrl: null, affectedParameter: undefined, evidence: ' \n ', cweId: null,
    confidence: '', technicalReference: null, executionTimestamp: null,
  } as Finding]} />);
  expect(screen.getByText('Score aproximado ZAP: 0.0')).toBeVisible();
  expect(await screen.findByText('CVSS 4.0 Base: 0.0')).toBeVisible();
  expect(screen.queryByText(/Categoria OWASP:|URL afetada:/)).not.toBeInTheDocument();

  const button = screen.getByRole('button', { name: 'Detalhes de Cabeçalho' });
  fireEvent.click(button);
  expect(panelFor(button).querySelector('dt')).toBeNull();
});

test('não apresenta CWE ou rótulo não versionado como se fosse categoria OWASP', () => {
  render(<ScanFindings findings={[{ ...finding, owaspCategory: 'A05', cweId: '79' }]} />);
  expect(screen.queryByText(/Categoria OWASP:/)).not.toBeInTheDocument();
});

test.each([
  ['javascript:alert(1)', false], ['//example.invalid', false],
  ['https:example.invalid', false], ['https://example.invalid/docs', true],
  ['http://example.invalid/docs', true],
])('preserva evidência literal e valida a referência %s', async (technicalReference, linked) => {
  render(<ScanFindings findings={[{ ...finding, technicalReference }]} />);
  const button = screen.getByRole('button', { name: 'Detalhes de Cabeçalho' });
  fireEvent.click(button);
  const panel = within(panelFor(button));
  const evidence = panel.getByText(finding.evidence!, { normalizer: value => value });
  expect(evidence.textContent).toBe(finding.evidence);
  expect(evidence.querySelector('strong')).toBeNull();
  if (linked) {
    const link = panel.getByRole('link', { name: technicalReference });
    expect(link).toHaveAttribute('href', technicalReference);
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  } else {
    expect(panel.getByText(technicalReference)).toBeVisible();
    expect(panel.queryByRole('link', { name: technicalReference })).not.toBeInTheDocument();
  }
  expect(await screen.findByText(/CVSS ainda não avaliado/)).toBeVisible();
});

test('o filtro distingue achados informativos de um resultado vazio', () => {
  render(<ScanFindings findings={[finding, { ...finding, id: 2, severity: 'INFORMATIONAL', title: 'Informação' }]} />);
  fireEvent.change(screen.getByLabelText('Filtrar risco ZAP'), { target: { value: 'INFORMATIONAL' } });
  expect(screen.getByRole('button', { name: 'Detalhes de Informação' })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Detalhes de Cabeçalho' })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Filtrar risco ZAP'), { target: { value: 'CRITICAL' } });
  expect(screen.getByText('Nenhum achado corresponde a este filtro.')).toBeInTheDocument();
});
