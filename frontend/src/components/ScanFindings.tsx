import React,{useState} from 'react';
import {Finding} from '../services/api';
import FindingCard from './FindingCard';

export default function ScanFindings({findings,onAssessmentSaved}:{findings:Finding[];onAssessmentSaved?:()=>void}){
  const [filter,setFilter]=useState('ALL');
  const rows=filter==='ALL'?findings:findings.filter(f=>f.severity===filter);
  return <section aria-label="Achados técnicos">
    <label htmlFor="findings-risk" className="mb-1 block text-sm">Filtrar risco ZAP</label>
    <select id="findings-risk" value={filter} onChange={e=>setFilter(e.target.value)} className="mb-4 rounded border border-white/20 bg-ink p-2 text-sm">
      <option value="ALL">Todos</option>{[['CRITICAL','Crítico'],['HIGH','Alto'],['MEDIUM','Médio'],['LOW','Baixo'],['INFORMATIONAL','Informativo']].map(([value,label])=><option key={value} value={value}>{label}</option>)}
    </select>
    {rows.length===0?<p className="text-sm text-slate-400">Nenhum achado corresponde a este filtro.</p>:<ul className="space-y-3">{rows.map(f=><FindingCard key={f.id} finding={f} onAssessmentSaved={onAssessmentSaved}/>)}</ul>}
  </section>;
}
