import React,{useState} from 'react';
import {Finding} from '../services/api';
import SeverityBadge from './SeverityBadge';
import CvssAssessmentPanel from './CvssAssessmentPanel';

export default function ScanFindings({findings,onAssessmentSaved}:{findings:Finding[];onAssessmentSaved?:()=>void}){
  const [filter,setFilter]=useState('ALL');
  const rows=filter==='ALL'?findings:findings.filter(f=>f.severity===filter);
  return <section aria-label="Achados técnicos">
    <label htmlFor="findings-risk" className="mb-1 block text-sm">Filtrar risco ZAP</label>
    <select id="findings-risk" value={filter} onChange={e=>setFilter(e.target.value)} className="mb-4 rounded border border-white/20 bg-ink p-2 text-sm">
      <option value="ALL">Todos</option>{[['CRITICAL','Crítico'],['HIGH','Alto'],['MEDIUM','Médio'],['LOW','Baixo'],['INFORMATIONAL','Informativo']].map(([value,label])=><option key={value} value={value}>{label}</option>)}
    </select>
    {rows.length===0?<p className="text-sm text-slate-400">Nenhum achado corresponde a este filtro.</p>:<ul className="space-y-3">{rows.map(f=><Card key={f.id} finding={f} onAssessmentSaved={onAssessmentSaved}/>)}</ul>}
  </section>;
}
const executionDateFormat = new Intl.DateTimeFormat('pt-BR', {
  dateStyle: 'short', timeStyle: 'medium', timeZone: 'UTC',
});

function Card({finding:f,onAssessmentSaved}:{finding:Finding;onAssessmentSaved?:()=>void}){
  const [expanded,setExpanded]=useState(false);const title=f.title||f.owaspCategory;
  const recommendation=f.recommendation??'Sem recomendação registrada';
  const executionDate = f.executionTimestamp ? new Date(f.executionTimestamp) : null;
  const hasExecutionDate = executionDate && Number.isFinite(executionDate.getTime());
  const metadata = [['Parâmetro',f.affectedParameter],['CWE',f.cweId],['WASC',f.wascId],['Confiança',f.confidence]];
  return <li className="min-w-0 rounded-xl border border-white/10 bg-panel p-4">
    <div className="mb-2 flex flex-wrap items-start justify-between gap-3"><h3 className="min-w-0 break-all font-medium">{title}</h3><span className="shrink-0 text-xs">Risco ZAP <SeverityBadge severity={f.severity}/></span></div>
    <dl className="mb-2 space-y-1 text-xs text-slate-300">
      {f.owaspCategory && <div><dt className="font-medium">Categoria OWASP</dt><dd className="break-all">{f.owaspCategory}</dd></div>}
      {f.affectedUrl && <div><dt className="font-medium">URL afetada</dt><dd className="break-all">{f.affectedUrl}</dd></div>}
    </dl>
    <p className="mb-2 break-words text-sm text-slate-300">{f.description.length>240?f.description.slice(0,240)+'…':f.description}</p>
    <p className="mb-3 text-xs text-slate-400">Score aproximado ZAP: {f.cvssScore.toFixed(1)} — {recommendation.length>180?recommendation.slice(0,180)+'…':recommendation}</p>
    <button type="button" aria-label={`Detalhes de ${title}`} aria-expanded={expanded} aria-controls={`finding-details-${f.id}`} onClick={()=>setExpanded(v=>!v)} className="rounded border border-white/20 px-3 py-1.5 text-sm text-accent focus-visible:ring-2 focus-visible:ring-accent">{expanded?'Recolher detalhes':'Detalhes, evidências e CVSS'}</button>
    <div id={`finding-details-${f.id}`} hidden={!expanded} className="mt-4 min-w-0">
    {expanded && <>
      {(metadata.some(([, value]) => Boolean(value)) || hasExecutionDate) && (
        <dl className="space-y-2 text-xs text-slate-400">
          {metadata.map(([label, value]) => value && (
            <div key={label}><dt className="font-medium text-slate-300">{label}</dt><dd className="break-all">{value}</dd></div>
          ))}
          {hasExecutionDate && <div><dt className="font-medium text-slate-300">Executado em (UTC)</dt><dd><time dateTime={executionDate.toISOString()}>{executionDateFormat.format(executionDate)}</time></dd></div>}
        </dl>
      )}
      {[["Descrição completa", f.description], ["Evidência técnica", f.evidence], ["Recomendação", f.recommendation], ["Referência técnica", f.technicalReference]].map(([label, value]) => value && (
        <div key={label} className="mt-4 min-w-0">
          <h4 className="mb-1 text-sm font-medium">{label}</h4>
          <pre tabIndex={0} aria-label={label ?? ''} className="max-h-80 overflow-auto whitespace-pre-wrap break-all rounded bg-ink/60 p-3 font-mono text-xs text-slate-300">{value}</pre>
        </div>
      ))}
      <CvssAssessmentPanel findingId={f.id} onSaved={onAssessmentSaved}/>
    </>}
    </div>
  </li>;
}
