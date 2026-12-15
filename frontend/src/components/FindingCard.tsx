import React, { useId, useState } from 'react';
import { Finding } from '../services/api';
import CvssAssessmentPanel from './CvssAssessmentPanel';
import SeverityBadge from './SeverityBadge';

function httpReference(value: string): string | undefined {
  if (!/^https?:\/\/[^/\\\s]/i.test(value)) return;

  try {
    const url = new URL(value);
    if (url.protocol === 'http:' || url.protocol === 'https:') return url.href;
  } catch {
    return undefined;
  }
}

export default function FindingCard({ finding, onAssessmentSaved }: {
  finding: Finding;
  onAssessmentSaved?: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [cvssScore, setCvssScore] = useState<number | undefined>();
  const panelId = useId();
  const title = finding.title?.trim() || finding.description?.trim() || `Achado #${finding.id}`;
  const category = finding.owaspCategory?.trim();
  const owasp = category && /^OWASP Top 10 (?:2021|2025) A(?:0[1-9]|10): /.test(category) ? category : undefined;
  const affectedUrl = finding.affectedUrl?.trim();
  const timestamp = finding.executionTimestamp?.trim();
  const executedAt = timestamp ? new Date(timestamp) : undefined;
  const details = [
    ['Descrição técnica', finding.description],
    ['Evidência técnica', finding.evidence],
    ['Parâmetro afetado', finding.affectedParameter],
    ['CWE', finding.cweId],
    ['WASC', finding.wascId],
    ['Confiança', finding.confidence],
    ['Referência técnica', finding.technicalReference],
    ['Data de execução', executedAt && !Number.isNaN(executedAt.getTime())
      ? executedAt.toLocaleString('pt-BR') : undefined],
    ['Recomendação', finding.recommendation],
  ].filter(([, value]) => value?.trim());

  return (
    <li className="min-w-0 rounded-xl border border-white/10 bg-panel p-4 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="min-w-0 font-medium">{title}</h3>
        {finding.severity && <span className="text-xs">Risco ZAP <SeverityBadge severity={finding.severity} /></span>}
      </div>
      <div className="mt-2 space-y-1 text-sm text-slate-300">
        {owasp && <p>Categoria OWASP: {owasp}</p>}
        {Number.isFinite(finding.cvssScore) && <p>Score aproximado ZAP: {finding.cvssScore.toFixed(1)}</p>}
        {cvssScore !== undefined && <p>CVSS 4.0 Base: {cvssScore.toFixed(1)}</p>}
        {affectedUrl && <p>URL afetada: {affectedUrl}</p>}
      </div>
      <button
        type="button"
        aria-label={`${expanded ? 'Recolher detalhes' : 'Detalhes'} de ${title}`}
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => setExpanded(value => !value)}
        className="mt-3 rounded border border-white/20 px-3 py-1.5 text-sm text-accent hover:bg-white/5 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
      >
        {expanded ? 'Recolher detalhes' : 'Detalhes'}
      </button>
      <div id={panelId} hidden={!expanded} className="mt-4 min-w-0">
        {expanded && details.length > 0 && (
          <dl className="space-y-3 text-sm text-slate-300">
            {details.map(([label, value]) => {
              const href = label === 'Referência técnica' && value ? httpReference(value.trim()) : undefined;
              return (
                <div key={label}>
                  <dt className="font-medium">{label}</dt>
                  <dd className={label === 'Evidência técnica'
                    ? 'mt-1 whitespace-pre-wrap rounded bg-ink/60 p-3 font-mono text-xs'
                    : 'whitespace-pre-wrap'}>
                    {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="text-accent underline">{value}</a> : value}
                  </dd>
                </div>
              );
            })}
          </dl>
        )}
        <CvssAssessmentPanel findingId={finding.id} onSaved={onAssessmentSaved} onScoreChange={setCvssScore} visible={expanded} />
      </div>
    </li>
  );
}
