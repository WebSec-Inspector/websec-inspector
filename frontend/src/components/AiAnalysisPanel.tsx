import React, { useEffect, useState } from 'react';
import { isAxiosError } from 'axios';
import { defineControls } from 'tempo-sdk/assets';
import { AiAnalysisResult, getAiCapability, requestAiAnalysis } from '../services/api';

function failureMessage(error: unknown): string {
  const code = isAxiosError(error) && error.response?.data && typeof error.response.data === 'object'
    ? (error.response.data as Record<string, unknown>).code
    : undefined;
  if (code === 'AI_RATE_LIMITED') return 'A cota gratuita foi atingida. Tente novamente mais tarde.';
  if (code === 'AI_NOT_CONFIGURED') return 'O assistente não está habilitado neste ambiente.';
  if (code === 'AI_PROVIDER_UNAVAILABLE') return 'O serviço de IA está temporariamente indisponível.';
  return 'Não foi possível gerar a análise. Tente novamente.';
}

export default function AiAnalysisPanel({ scanId }: { scanId: number }) {
  const [available, setAvailable] = useState<boolean | null>(null);
  const [availabilityError, setAvailabilityError] = useState(false);
  const [result, setResult] = useState<AiAnalysisResult | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getAiCapability(controller.signal)
      .then(capability => setAvailable(capability.available))
      .catch(() => {
        if (!controller.signal.aborted) setAvailabilityError(true);
      });
    return () => controller.abort();
  }, []);

  async function generateAnalysis() {
    setPending(true);
    setError(null);
    try {
      setResult(await requestAiAnalysis(scanId));
    } catch (requestError) {
      setError(failureMessage(requestError));
    } finally {
      setPending(false);
    }
  }

  return (
    <section aria-labelledby="ai-analysis-title" className="mb-6 rounded-xl border border-accent/30 bg-panel p-5">
      <h2 id="ai-analysis-title" className="text-lg font-semibold">Análise assistida por IA</h2>
      <p className="mt-2 text-sm text-slate-300">
        A análise é uma orientação, pode conter erros e não altera o risco ZAP nem a avaliação CVSS.
      </p>
      <p className="mt-2 text-xs text-slate-400">
        Ao solicitar, título, categoria, severidade ZAP, descrição, recomendação, CWE e WASC são enviados à Groq.
        Domínio, URL afetada, parâmetro, evidência e score não são enviados. A Groq informa que não retém pedidos
        de inferência por padrão, mas pode registrar conteúdo temporariamente para confiabilidade ou investigação
        de abuso, por até 30 dias.
      </p>

      {availabilityError && (
        <p className="mt-3 text-sm text-risk-high" role="alert">
          Não foi possível verificar a disponibilidade do assistente.
        </p>
      )}
      {!availabilityError && available === null && (
        <p className="mt-3 text-sm text-slate-400" role="status">Verificando disponibilidade do assistente…</p>
      )}
      {!availabilityError && available === false && (
        <p className="mt-3 text-sm text-slate-400" role="status">
          O assistente não está habilitado neste ambiente. Peça ao administrador para ativá-lo.
        </p>
      )}
      {!availabilityError && available && !result && (
        <button
          type="button"
          onClick={generateAnalysis}
          disabled={pending}
          className="mt-4 rounded-md bg-accent px-4 py-2 text-sm font-medium text-ink hover:opacity-90 disabled:cursor-wait disabled:opacity-60"
        >
          {pending ? 'Analisando achados…' : 'Gerar análise dos achados'}
        </button>
      )}
      {error && <p className="mt-3 text-sm text-risk-high" role="alert">{error}</p>}
      {result && (
        <div className="mt-4 border-t border-white/10 pt-4" aria-live="polite">
          <p className="mb-2 text-xs text-slate-400">
            {result.analyzedFindings} achados analisados
            {result.omittedFindings > 0 ? `; ${result.omittedFindings} omitidos pelo limite` : ''}
            {' · '}{new Date(result.generatedAt).toLocaleString('pt-BR')}
          </p>
          <div className="whitespace-pre-wrap text-sm leading-6 text-slate-200">{result.analysis}</div>
        </div>
      )}
    </section>
  );
}

defineControls(AiAnalysisPanel, {
  scanId: { type: 'number' },
});
