# QA — issue #52 e validação integrada

Esta pasta contém dois níveis de validação:

- testes de API e componentes, rápidos e repetíveis;
- fluxos integrados com Docker Compose e OWASP ZAP real, executados somente
  contra um fixture local descartável.

## Suítes locais

Node.js 20+ e Python 3.12. Na raiz do projeto:

```powershell
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run test:regressions
npm --prefix frontend run build
python -m pip install -r worker/requirements.txt
python -m unittest discover -s worker/tests -v
```

Os testes PostgreSQL do worker e do backend ficam condicionados às variáveis
`TEST_POSTGRES_DSN` e `TEST_POSTGRES_JDBC`. O workflow prepara um banco
descartável para essas suítes.

## API sem ZAP

```powershell
docker compose up -d --build
npm --prefix qa ci
node --test qa/api.system.test.mjs
```

`qa/api.system.test.mjs` cria contas QA e scans pendentes e verifica
autenticação, isolamento, `domainId`, histórico e erros. Não publica desafios,
não inicia ZAP e não usa domínios externos.

## Fluxo completo local

O fluxo abaixo cria um fixture HTTPS/HTTP em `host.docker.internal`, emite um
token antecipado, publica a meta tag no HTML servido pelo fixture, cria o scan
com o mesmo desafio, comprova a propriedade, executa ZAP, consulta o histórico,
gera/baixa o PDF e valida a entrega no MailHog quando `QA_EXPECT_EMAIL=1`.
Também cobre cancelamento persistido, confirmação tardia e isolamento entre
contas.

```powershell
$env:QA_ALLOW_ACTIVE_LOCAL_SCAN = "1"
$env:QA_EXPECT_EMAIL = "1"
node qa/local-flow.mjs
```

O script permite somente o fixture fixo do próprio processo. Não há variável
para substituir o alvo por um site externo. As portas 80 e 443 precisam estar
livres; o fixture é encerrado em `finally`. Os resultados sanitizados ficam em
`qa/artifacts/local-flow-current/results.json`.

## Jornada E2E pelo navegador

O roteiro manual com ambiente local seguro e alvo fixture está em
[`docs/demo-runbook.md`](../docs/demo-runbook.md).

`browser/complete-flow.spec.mjs` complementa o fluxo de API acima. Ele cadastra
uma conta descartável pela tela, submete somente `https://host.docker.internal`,
publica o token no fixture local pelo próprio processo de teste, confirma a
propriedade pela interface, acompanha o estado até `COMPLETED` e solicita e
baixa o PDF pela tela. O scan precisa terminar em `Concluída`; falha, estado
inesperado ou timeout faz o teste falhar.

Com o stack completo ativo (incluindo frontend em `http://127.0.0.1:5173`) e as
portas locais 80 e 443 livres:

```powershell
docker compose up -d --build
npm --prefix qa ci
Set-Location qa
npx playwright install chromium
Set-Location ..
npm --prefix qa run test:e2e:browser
```

No runner Linux do GitHub Actions, instale também as dependências do sistema:

```bash
cd qa
npx playwright install --with-deps chromium
npm run test:e2e:browser
```

O teste usa um único worker e não aceita alvo por argumento ou variável de
ambiente. Trace, vídeo e screenshots automáticos ficam desligados para evitar
capturar senha, sessão ou token de propriedade. `qa/artifacts/browser-e2e/`
recebe somente `results.json` sanitizado, com etapa, estados observados, ID do
scan e validação da assinatura `%PDF-`; não registra credenciais nem token.
O navegador do Playwright é encerrado pelo runner e o fixture é sempre fechado
em `finally`. Este caso percorre a UI real; `api.system.test.mjs`,
`local-flow.mjs` e `recovery-flow.mjs` continuam necessários para suas provas
complementares de API, ZAP e recuperação do worker.

## Queda e recuperação real do worker

```powershell
$env:QA_ALLOW_ACTIVE_LOCAL_SCAN = "1"
$env:WORKER_LEASE_SECONDS = "60"
node qa/recovery-flow.mjs
```

`qa/recovery-flow.mjs` espera o scan entrar em `RUNNING`, executa
`docker compose kill worker`, inicia o worker novamente e espera a expiração do
lease. O teste exige `COMPLETED`, `attempt_count >= 2` e consistência entre os
achados persistidos e a resposta da API. O alvo continua sendo somente o
fixture local.

## Staging sem cartão

O workflow [`staging-e2e.yml`](../.github/workflows/staging-e2e.yml) executa a
suíte em um runner Linux descartável do GitHub Actions. Ele sobe PostgreSQL,
Redis, backend, frontend, worker, ZAP e MailHog; executa o fluxo integrado e o
ensaio de recuperação; publica JSONs sanitizados como artefato; e remove os
volumes ao final.

Para executar manualmente, abra **Actions → Staging E2E → Run workflow**. O
workflow também roda após push em `main`. A variável `WORKER_LEASE_SECONDS=10`
é exclusiva do ensaio para reduzir o tempo de recuperação; o padrão da
aplicação continua sendo 60 segundos.

## Limites da evidência

- O fixture não representa um site externo e os achados ZAP dele não são uma
  auditoria do próprio WebSec Inspector.
- O runner é efêmero; a execução comprova o stack e o release, mas não oferece
  disponibilidade 24/7 nem persistência de dados.
- O Quick Tunnel documentado em [`docs/github-actions-staging.md`](../docs/github-actions-staging.md)
  é opcional e temporário.
- Nenhuma credencial de produção, senha, JWT, chave ou token de propriedade é
  salvo nos artefatos.
