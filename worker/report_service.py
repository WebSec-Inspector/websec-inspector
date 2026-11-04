"""
Geração de relatório PDF (RF09); transporte SMTP em email_service.py.
"""

import os
import logging

from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors

try:
    from .zap_parser import RISK_LEVELS
except ImportError:
    from zap_parser import RISK_LEVELS

log = logging.getLogger("report_service")

REPORTS_DIR = os.getenv("REPORTS_DIR", "/data/reports")

SEVERITY_ORDER = ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFORMATIONAL')
FINGERPRINT_VERSION = 1
# Colunas cobertas pela versão 1. Mudar esta lista exige incrementar FINGERPRINT_VERSION.
FINGERPRINT_V1_COLUMNS = frozenset((
    'id', 'scan_id', 'owasp_category', 'description', 'cvss_score', 'severity', 'recommendation',
    'title', 'confidence', 'affected_url', 'affected_parameter', 'evidence', 'cwe_id', 'wasc_id',
    'technical_reference', 'execution_timestamp', 'zap_rule_id', 'http_method'))


# --- Rastreabilidade e reprodutibilidade (#29) -------------------------------
# Funções puras: dependem apenas dos dados persistidos, nunca do horário de emissão.

def _canonical_number(value) -> str:
    """Texto decimal exato, sem zeros à direita e sem depender do contexto decimal da thread."""
    from decimal import Decimal
    number = value if isinstance(value, Decimal) else Decimal(str(value))  # construtor é exato
    if not number.is_finite():
        return str(number)  # NaN, Infinity, -Infinity
    text = format(number, 'f')  # formatação 'f' sem precisão não arredonda
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def _canonical_value(value):
    """Serialização estável de um valor de coluna para a impressão digital (versão 1).

    Números viram {"n": "<decimal>"} para nunca colidir com textos: 5, 5.0 e
    Decimal('5.00') -> {"n": "5"}; o texto '5' continua "5".
    """
    from datetime import date, datetime, timezone
    from decimal import Decimal
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float, Decimal)):
        return {'n': _canonical_number(value)}
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


def canonical_findings(scan_id, findings) -> bytes:
    """JSON canônico (chaves ordenadas, achados ordenados por id) dos achados persistidos."""
    import json
    def row_key(row):
        raw = row.get('id')
        valid = isinstance(raw, int) and not isinstance(raw, bool)
        return (not valid, raw if valid else 0, json.dumps(row['canonical'], sort_keys=True, ensure_ascii=False))
    rows = [{'id': dict(f).get('id'),
             'canonical': {k: _canonical_value(v) for k, v in dict(f).items()
                           if k in FINGERPRINT_V1_COLUMNS}} for f in findings]
    rows.sort(key=row_key)
    payload = {'version': FINGERPRINT_VERSION, 'scan_id': int(scan_id), 'findings': [r['canonical'] for r in rows]}
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def findings_fingerprint(scan_id, findings) -> str:
    """SHA-256 hexadecimal sobre canonical_findings; recalculável a partir do banco."""
    import hashlib
    return hashlib.sha256(canonical_findings(scan_id, findings)).hexdigest()


def classification_rows():
    """Tabela risco ZAP -> severidade -> score aproximado, derivada de zap_parser.RISK_LEVELS."""
    rows = [(risk.capitalize(), severity, f'{score:.1f}') for risk, (severity, score) in RISK_LEVELS.items()]
    emitted = {severity for severity, _ in RISK_LEVELS.values()}
    missing = [('Não emitido pelo ZAP', s, 'Não aplicável') for s in SEVERITY_ORDER if s not in emitted]
    return missing + rows


def executive_summary_lines(findings):
    """Narrativa curta do resumo executivo, apenas com dados persistidos."""
    from collections import Counter
    if not findings:
        return ['Nenhum achado foi persistido para esta varredura. A análise automatizada não registrou alertas, '
                'o que não garante ausência de vulnerabilidades.']
    # Mesmo padrão da tabela de severidades do relatório.
    counts = Counter(f.get('severity', 'INFORMATIONAL') for f in findings)
    urls = {f.get('affected_url') for f in findings if f.get('affected_url')}
    if urls:
        lines = [f'Foram registrados {len(findings)} achado(s) em {len(urls)} URL(s) afetada(s) distinta(s).']
    else:
        lines = [f'Foram registrados {len(findings)} achado(s); a URL afetada não foi registrada.']
    without_url = sum(1 for f in findings if not f.get('affected_url'))
    if urls and without_url:
        lines.append(f'Em {without_url} achado(s) a URL afetada não foi registrada.')
    highest = next((s for s in SEVERITY_ORDER if counts[s]), None)
    if highest is None:
        lines.append('A severidade dos achados não foi registrada.')
    elif highest == 'INFORMATIONAL':
        lines.append(f'Não há achados com risco classificado; todos os {counts[highest]} achado(s) '
                     'são INFORMATIONAL.')
    else:
        lines.append(f'Maior severidade encontrada: {highest} ({counts[highest]} achado(s)).')
    categories = Counter(c for c in (str(f.get('owasp_category') or '').strip() for f in findings)
                         if c and c.upper() != 'N/A')
    if categories:
        top = sorted(categories.items(), key=lambda item: (-item[1], item[0]))[:3]
        lines.append('Categorias (CWE/WASC) mais frequentes: '
                     + ', '.join(f'{name} ({count})' for name, count in top) + '.')
    else:
        lines.append('Nenhum achado possui categoria (CWE/WASC) registrada.')
    return lines


def utc_isoformat(value):
    """Datas com fuso são convertidas para UTC; a sessão do banco pode usar outro fuso."""
    from datetime import datetime, timezone
    if isinstance(value, datetime) and value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.isoformat() if hasattr(value, 'isoformat') else value


def finding_trace_fields(finding):
    """Identificadores de evidência ZAP e do registro persistido de um achado."""
    stamp = utc_isoformat(finding.get('execution_timestamp'))
    missing = 'Não registrado'
    return [('ID do achado persistido', finding.get('id') if finding.get('id') is not None else missing),
            ('Regra ZAP (pluginId/alertRef)', finding.get('zap_rule_id') or missing),
            ('Método HTTP', finding.get('http_method') or missing),
            ('Horário do alerta ZAP (UTC)', stamp or missing)]


def classification_section(paragraph):
    """Flowables da metodologia de classificação (mapeamento explícito)."""
    data = [[paragraph('Risco ZAP'), paragraph('Severidade'), paragraph('Score aproximado (não CVSS)')]]
    data += [[paragraph(c) for c in row] for row in classification_rows()]
    table = Table(data, colWidths=[160, 150, 165], repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e2e8f0')),
                               ('LINEBELOW',(0,0),(-1,0),1,colors.HexColor('#64748b')),
                               ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    return [paragraph('Metodologia de classificação', 'Heading3'),
            paragraph('A severidade é derivada diretamente do risco atribuído pelo OWASP ZAP a cada alerta, '
                      'conforme a tabela abaixo. O ZAP não emite risco crítico; a severidade CRITICAL não é '
                      'atribuída automaticamente. O score é um valor fixo por nível de risco, não um cálculo CVSS.'),
            Spacer(1,6), table]


def traceability_section(scan_id, file_key, findings, paragraph):
    """Flowables de rastreabilidade: emissão (linha de reports) e impressão digital dos achados."""
    return [paragraph('Rastreabilidade e reprodutibilidade', 'Heading3'),
            paragraph(f'Identificador da emissão: {file_key}'),
            paragraph(f'Achados persistidos considerados: {len(findings)} (varredura {scan_id})'),
            paragraph(f'Impressão digital SHA-256 dos achados (v{FINGERPRINT_VERSION}): '
                      f'{findings_fingerprint(scan_id, findings)}'),
            paragraph('A impressão digital é calculada sobre as colunas da versão 1 dos achados persistidos desta '
                      'varredura, ordenados por id, em JSON canônico, e não depende do horário de emissão. '
                      'Ela pode ser recalculada a partir do banco com report_service.findings_fingerprint; '
                      'valores iguais indicam que essas colunas não mudaram no banco desde a emissão. Ela não autentica '
                      'o arquivo PDF nem cobre domínio, alvo, estado ou horários da varredura.')]


def generate_pdf_report(scan_id: int, hostname: str, findings: list[dict], *, metadata=None, file_key=None) -> str:
    """Render only escaped text, then atomically publish a complete file."""
    from collections import Counter
    from datetime import datetime, timezone
    from pathlib import Path
    import tempfile
    from xml.sax.saxutils import escape

    metadata = metadata or {}
    root = Path(REPORTS_DIR)
    root.mkdir(parents=True, exist_ok=True)
    key = file_key or f"scan-{scan_id}.pdf"
    if Path(key).name != key or not key.endswith('.pdf'):
        raise ValueError('Invalid report key')
    path = root / key
    styles = getSampleStyleSheet()
    styles['Normal'].fontSize = 9
    styles['Normal'].leading = 13
    styles['Normal'].wordWrap = 'CJK'
    styles['Heading2'].spaceBefore = 14
    styles['Heading2'].keepWithNext = True
    styles['Heading3'].keepWithNext = True

    def paragraph(value, style='Normal'):
        text = escape(str(value if value is not None else 'Não informado'))
        return Paragraph(text.replace('\n','<br/>'), styles[style])

    def field(label, value):
        return paragraph(f'{label}: {value if value is not None else "Não informado"}')

    def moment(value):
        return utc_isoformat(value) or 'Não informado'

    story = [Spacer(1,72), paragraph('WebSec Inspector', 'Title'),
             paragraph('Relatório de segurança', 'Heading1'),
             field('Domínio', hostname), field('Varredura', scan_id),
             field('Alvo utilizado', metadata.get('target', 'Não registrado na execução legada')),
             field('Estado', metadata.get('status','COMPLETED')),
             field('Início (UTC)',moment(metadata.get('started_at'))),
             field('Conclusão (UTC)',moment(metadata.get('finished_at'))),
             field('Emissão (UTC)',datetime.now(timezone.utc).isoformat()),
             Spacer(1,24),
             paragraph('Análise automatizada; os achados requerem validação humana. A ausência de achados não garante ausência de vulnerabilidades.'),
             PageBreak(), paragraph('Resumo executivo', 'Heading1')]
    start, finish = metadata.get('started_at'), metadata.get('finished_at')
    duration = f'{max(0,int((finish-start).total_seconds()))} segundos' if start and finish else 'Não disponível'
    story += [field('Duração',duration),paragraph('Resumo', 'Heading2'),field('Total de achados',len(findings))]
    counts = Counter(f.get('severity','INFORMATIONAL') for f in findings)
    data = [[paragraph('Risco ZAP'),paragraph('Quantidade')]]
    for severity in ('CRITICAL','HIGH','MEDIUM','LOW','INFORMATIONAL'):
        data.append([paragraph(severity),paragraph(counts[severity])])
    summary=Table(data,colWidths=[330,145],repeatRows=1,hAlign='LEFT')
    summary.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e2e8f0')),
                                ('LINEBELOW',(0,0),(-1,0),1,colors.HexColor('#64748b')),
                                ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
    story += [paragraph(line) for line in executive_summary_lines(findings)]
    story += [Spacer(1,10),summary,paragraph('Metodologia e limites', 'Heading2'),
              paragraph('Análise automatizada com OWASP ZAP. Os achados são indícios técnicos e precisam de validação humana. '
                        'A ausência de achados não garante ausência de vulnerabilidades. O score apresentado é aproximado, '
                        'derivado da classificação de risco; não é um cálculo CVSS validado. Evidências podem conter dados sensíveis.')]
    story += classification_section(paragraph)
    story += traceability_section(scan_id, key, findings, paragraph)
    """
                        'derivado da classificação de risco; não é um cálculo CVSS validado. Quando houver avaliação CVSS, '
                        'ela identifica versão, vetor e justificativa do avaliador. Evidências podem conter dados sensíveis.')]
    """
    if not findings:
        story.append(paragraph('A varredura foi concluída sem achados registrados.'))
    for index, finding in enumerate(findings,1):
        story += [paragraph(f'{index}. {finding.get("title") or finding.get("owasp_category") or "Achado"}','Heading2')]
        if finding.get('cvss_version')=='4.0' and finding.get('cvss_vector'):
            story += [paragraph('CVSS 4.0 Base','Heading3'),
                field('Pontuação CVSS-B',finding.get('cvss_base_score')),
                field('Gravidade CVSS',finding.get('cvss_severity')),
                field('Vetor CVSS',finding.get('cvss_vector')),
                field('Justificativa da avaliação',finding.get('cvss_justification')),
                field('Avaliado em (UTC)',moment(finding.get('cvss_assessed_at')))]
        else:
            story.append(paragraph('CVSS ainda não avaliado; o risco ZAP abaixo não determina métricas CVSS.'))
        for label, key_name in [('Categoria (CWE/WASC)','owasp_category'),('Severidade','severity'),
             ('Score aproximado (não CVSS)','cvss_score'),('Confiança','confidence'),
             ('URL afetada','affected_url'),('Parâmetro','affected_parameter'),('CWE','cwe_id'),('WASC','wasc_id')]:
            story.append(field(label,finding.get(key_name)))
        story += [field(label, value) for label, value in finding_trace_fields(finding)]
        for title, key_name in [('Descrição','description'),('Evidência','evidence'),
                                ('Recomendação','recommendation'),('Referência técnica','technical_reference')]:
            story.append(paragraph(title,'Heading3'))
            # Separate flowables avoid rows or paragraphs taller than a page.
            text = str(finding.get(key_name) or 'Não informado')
            for offset in range(0,len(text),2000):
                story.append(paragraph(text[offset:offset+2000]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica',8)
        canvas.setFillColor(colors.HexColor('#64748b'))
        canvas.drawString(60,30,f'WebSec Inspector | Varredura {scan_id}')
        canvas.drawRightString(A4[0]-60,30,f'Página {doc.page}')
        canvas.restoreState()

    fd, temporary = tempfile.mkstemp(prefix='.report-',suffix='.tmp',dir=root)
    os.close(fd)
    try:
        doc=SimpleDocTemplate(temporary,pagesize=A4,leftMargin=60,rightMargin=60,topMargin=48,bottomMargin=52)
        doc.build(story,onFirstPage=footer,onLaterPages=footer)
        if os.path.getsize(temporary)>32*1024*1024:
            raise ValueError('PDF size exceeds the download limit')
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)
    log.info('Report published for scan %s',scan_id)
    return str(path)
