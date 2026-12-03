# Relatórios PDF persistidos

## Funcionamento

A conclusão da varredura grava os achados, o estado COMPLETED e o pedido PENDING na mesma transação. A emissão usa os achados persistidos; não executa o scanner. O worker consulta a fila de relatórios entre iterações, inclusive após reinício.

Estados do relatório: PENDING, GENERATING, READY e FAILED. NOT_REQUESTED e MISSING são estados de apresentação da API para ausência de pedido ou arquivo indisponível. A tentativa tem token e lease de 20 minutos; resultado de tentativa antiga não substitui outro. Quedas podem ser recuperadas até três reivindicações. Falha de emissão fica FAILED e exige retentativa explícita; ela não altera COMPLETED. Uma varredura em curso pode adiar a geração até a próxima iteração do worker.

## API autenticada

- `GET /api/scans/{id}/report`: estado, emissão, versão e código sanitizado; não retorna caminho interno.
- `POST /api/scans/{id}/report`: solicita ou repete a geração de varredura concluída. Pedidos concorrentes convergem em um Report por scan; pedidos em andamento/prontos permanecem idempotentes. Permite pedir o PDF de scans legados concluídos.
- `GET /api/scans/{id}/report/download`: PDF como anexo, sem cache. Exige arquivo pronto com cabeçalho PDF e tamanho de até 32 MiB. A validação de disponibilidade não faz análise completa de integridade do formato.

Proprietário, gerente dentro do escopo e administrador seguem as regras existentes. Outra conta, gerente fora do escopo e scans excluídos recebem 404. O cliente nunca fornece caminho de arquivo.

## Persistência e conteúdo

Migração 008 acrescenta estado e controle de geração sem alterar as migrations 001–007, contas, scans ou achados. Reports legados são regenerados, preservando registros/IDs e sent_at; caminhos antigos não são publicados como URLs. O volume reports_data permanece gravável pelo worker e é montado somente para leitura no backend. Não há bucket nem acesso público.

Cada tentativa usa nome distinto, arquivo temporário e publicação por substituição atômica. Apenas a tentativa que ainda possui o lease publica o nome no banco. Temporários são removidos quando uma emissão falha normalmente; queda abrupta pode deixar temporários/arquivos órfãos. Limpeza automatizada e retenção de arquivos individuais ficam para evolução; nenhum arquivo antigo é apagado por esta mudança.

O conteúdo inclui domínio, alvo inferido pelo comportamento atual do scanner, tempos UTC/duração, estado, resumo de severidades, evidência, recomendação e metodologia. A URL original continua uma pendência de #28 e não deve ser apresentada como preservada. Score aproximado é identificado como não CVSS. Textos do alvo são escapados e tratados como texto; tabelas/resumos e parágrafos extensos são paginados.

## Rastreabilidade e reprodutibilidade (#29)

O PDF é montado apenas com a varredura e os achados persistidos (`SELECT * FROM findings WHERE scan_id=... ORDER BY id`); nenhuma seção nova consulta o ZAP. Além do conteúdo acima, o relatório apresenta:

- **Resumo executivo**: total de achados, número de URLs afetadas distintas (ou aviso de que a URL não foi registrada), maior severidade encontrada (ou aviso de que só há achados INFORMATIONAL, sem risco classificado) e até três categorias mais frequentes. As categorias são os valores da coluna `owasp_category`, que hoje guardam identificadores CWE/WASC (por exemplo, `CWE-79`, `WASC-15`), e não categorias do OWASP Top 10; valores ausentes ou `N/A` ficam de fora. Sem achados, informa que nada foi persistido e que isso não garante ausência de vulnerabilidades.
- **Metodologia de classificação**: tabela risco ZAP → severidade → score aproximado gerada a partir de `zap_parser.RISK_LEVELS` (fonte única). O ZAP não emite risco crítico; por isso CRITICAL aparece como "Não emitido pelo ZAP" e nunca é atribuída automaticamente. O score é fixo por nível de risco e não é CVSS.
- **Identificadores por achado**: id do achado persistido, regra ZAP (`zap_rule_id`, pluginId/alertRef), método HTTP e horário do alerta ZAP em UTC. Achados legados sem esses dados exibem "Não registrado".
- **Identificador da emissão**: o nome do arquivo (`scan-{id}-{token}.pdf`), igual a `reports.pdf_url` quando a tentativa publica o resultado; liga o PDF à linha de `reports`.
- **Impressão digital SHA-256 dos achados**: calculada por `report_service.findings_fingerprint(scan_id, findings)`.

Horários com fuso são convertidos para UTC antes de impressos, independentemente do fuso da sessão do banco.

### Recalcular a impressão digital

Algoritmo da versão 1 (verificável sem o código do projeto):

1. Leia todas as linhas de `findings` da varredura (`SELECT * FROM findings WHERE scan_id = N`). Use somente as colunas da versão 1: `id`, `scan_id`, `owasp_category`, `description`, `cvss_score`, `severity`, `recommendation`, `title`, `confidence`, `affected_url`, `affected_parameter`, `evidence`, `cwe_id`, `wasc_id`, `technical_reference`, `execution_timestamp`, `zap_rule_id`, `http_method`.
2. Converta cada linha em um objeto JSON cujas chaves são os nomes das colunas, com os valores codificados assim:
   - `NULL` → `null`; booleano → `true`/`false`; texto → string JSON sem alteração.
   - Número (inteiro, `double precision` ou `numeric`) → objeto `{"n": "<decimal>"}`, em que `<decimal>` é a representação decimal exata, sem expoente, sem zeros à direita na parte fracionária e sem ponto final; zero é `"0"`. Assim, `5`, `5.0` e `5.00` viram `{"n":"5"}`, `8.50` vira `{"n":"8.5"}`, e o texto `"5"` nunca colide com o número 5. Um `double precision` é lido pela sua representação decimal mais curta (a de `repr` em Python). NaN e infinitos viram `"NaN"`, `"Infinity"` ou `"-Infinity"` dentro de `{"n": ...}`.
   - `timestamptz` → string ISO 8601 convertida para UTC (`2026-01-02T03:04:05+00:00`, com microssegundos quando houver); data/hora sem fuso → ISO 8601 sem conversão.
   - Binário → hexadecimal minúsculo; qualquer outro tipo → seu texto.
3. Ordene os achados por `id` crescente.
4. Monte `{"findings": [...], "scan_id": N, "version": 1}` (aqui `scan_id` e `version` são inteiros JSON simples).
5. Serialize em JSON com chaves ordenadas em todos os níveis, separadores `,` e `:` sem espaços, caracteres não ASCII escritos literalmente (sem sequências de escape Unicode) e codificação UTF-8.
6. Calcule o SHA-256 desses bytes, em hexadecimal minúsculo.

O horário de emissão, o fuso da sessão do banco e o contexto decimal do Python não participam do cálculo; emissões diferentes dos mesmos dados produzem o mesmo valor.

Dentro do contêiner do worker, o Dockerfile copia `worker/` para `/app`, então o módulo é de nível superior (por exemplo, em `docker compose exec worker python`):

```python
from psycopg2.extras import RealDictCursor
from report_service import findings_fingerprint

with conn.cursor(cursor_factory=RealDictCursor) as cur:
    cur.execute('SELECT * FROM findings WHERE scan_id=%s', (scan_id,))
    print(findings_fingerprint(scan_id, cur.fetchall()))
```

A partir da raiz do repositório (desenvolvimento ou testes), o import é `from worker.report_service import findings_fingerprint`; o restante é igual.

Valor igual ao impresso no PDF indica que as colunas da versão 1 dos achados não mudaram no banco desde a emissão. Não prova que o arquivo PDF está íntegro (o texto pode ser editado mantendo o valor impresso) e não cobre domínio, alvo, estado ou horários da varredura. Valor diferente indica que os achados foram alterados ou regravados depois da emissão; nesse caso, gere o relatório novamente. Colunas novas em `findings` ficam fora da versão 1; incluí-las exige uma nova versão.

O envio automático para destinatário de teste foi retirado do caminho de conclusão; a entrega real e rastreável por proprietário depende da etapa T5 (#31/#23). Esta PR não comprova envio de e-mail externo.

## Verificação antes e depois do merge

Antes: testes PostgreSQL de conclusão/pedido, recuperação de lease, falha de PDF sem alterar resultado, autorização e download; testes frontend; PDFs de zero achados e múltiplas páginas inspecionados visualmente.

Depois: atualizar main sem restaurar arquivos antigos; conferir alterações de Jaçanã e eventuais mudanças simultâneas; verificar CI/CD do SHA integrado; conferir version.txt e saúde da API; validar em ambiente controlado um scan concluído → geração → download → conteúdo, acesso negado por outra conta e retentativa sem reexecutar ZAP. Registrar evidência na issue antes de fechar #29/#22/#49. HTTP 200 e CI da branch sozinhos não comprovam o fluxo implantado.
