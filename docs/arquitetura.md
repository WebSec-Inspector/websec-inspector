# WebSec Inspector — Arquitetura

**Atualizado em:** 14/12/2026

**Base comparativa:** `main` em `2d2dbe9`; o estado descrito inclui as alterações desta branch em 14/12/2026, ainda sem publicação em produção.

Este documento descreve o comportamento que existe no repositório nesse corte. Os itens identificados como parciais ou pendentes não devem ser tratados como controles ou operação comprovados.

---

## 1. Visão arquitetural

O sistema separa interface, API, persistência, execução do scanner e geração de relatórios. PostgreSQL mantém o estado durável dos scans e das tarefas; Redis apenas acorda o worker para que ele consulte tarefas pendentes.

```text
Navegador
   │ HTTP/JSON
   ▼
Frontend React + TypeScript
   │ /api
   ▼
API Spring Boot ─────────────── PostgreSQL
   │                                  ▲
   ├── Redis (aviso) ───────────────┐  │ claim, lease, heartbeat,
   │                                ▼  │ resultados e estados
   │                          Worker Python
   │                           ├── OWASP ZAP dedicado
   │                           ├── PDF → volume persistente
   │                           └── SMTP → Mailpit local
   └── download autenticado de PDF
```

O ZAP e a API não têm saída direta para a Internet na composição. O ZAP usa somente a rede interna `zap_egress_client` para chegar ao serviço `scan-egress`; a API usa outra rede interna e o serviço `backend-egress` para verificar meta tags. A verificação TXT usa `backend-dns`, que aceita somente consultas TXT e consulta Cloudflare DNS-over-HTTPS pelo proxy `backend-egress`; o serviço não tem rota pública direta. Cada proxy tem sua própria rede bridge de saída. O código compartilhado resolve cada destino, rejeita respostas DNS que incluam endereços locais, reservados ou especiais, permite HTTP/HTTPS nas portas 80/443 e conecta ao IP já validado. Redirecionamentos do ZAP passam novamente por `scan-egress`. A exceção para `host.docker.internal` e `juice-shop` existe apenas no Compose local; produção fixa `SCAN_EGRESS_ALLOW_DEV_FIXTURE=false`. A publicação dessas mudanças e a confirmação da topologia na VM ainda são necessárias antes de liberar scans públicos.

---

## 2. Containers e ambientes

O `docker-compose.yml` local define:

| Serviço | Função |
|---|---|
| `frontend` | Interface React servida pelo servidor de desenvolvimento. |
| `backend` | API REST Spring Boot, autenticação e regras de negócio. |
| `postgres` | Estado durável, domínio, scans, findings, avaliações CVSS e relatórios. |
| `redis` | Avisos de trabalho para o worker; não é a fonte de verdade da fila. |
| `worker` | Reivindica tarefas no PostgreSQL e coordena ZAP, PDF e e-mail. |
| `zap` | Instância dedicada de OWASP ZAP. |
| `scan-egress` | Proxy HTTP/CONNECT que valida e fixa o destino antes da conexão; sem porta publicada no host. |
| `backend-egress` | Proxy independente, com as mesmas regras, usado somente pela verificação de domínio da API. |
| `backend-dns` | Serviço interno limitado a TXT; consulta Cloudflare DNS-over-HTTPS somente pelo proxy `backend-egress`. |
| `migrate` | Aplica migrações SQL versionadas antes da API e do worker. |
| `mailhog` | Captura local de e-mail para desenvolvimento. |
| `juice-shop` | Fixture local descartável usada em validações autorizadas. |
| `prometheus`, `grafana` | Serviços opcionais do perfil local de monitoramento. |

Em produção, [`infra/production/compose.yml`](../infra/production/compose.yml) define Caddy, frontend, backend, PostgreSQL, Redis, worker, ZAP, Mailpit e um serviço de migração. O Caddy termina HTTPS; os serviços de dados e processamento não publicam portas no host. PDFs usam volume compartilhado e o backend o monta somente para leitura. Mailpit é uma caixa de captura, não um provedor de entrega para destinatários reais.

As redes `app_internal`, `zap_api`, `zap_egress_client`, `backend_egress_client` e `scan_targets` são internas. Na composição de produção, `scan-egress` e `backend-egress` recebem redes bridge de saída independentes; o worker mantém a saída necessária ao SMTP configurado. Portas de desenvolvimento publicadas no host ficam limitadas a `127.0.0.1`. O estado de hospedagem e as evidências operacionais estão em [`hospedagem.md`](hospedagem.md). A revisão registrada no relatório em 11/12/2026 descreveu scans públicos bloqueados e a primeira ativação automática ainda dependente de acesso ao GHCR e do temporizador; esta revisão do código não verifica a VM ao vivo.

---

## 3. Autenticação e autorização

- A API emite access JWT com expiração padrão de 15 minutos.
- Refresh tokens opacos são rotacionados e mantidos em sessões persistentes; logout e replay revogam a família de refresh.
- Um access JWT já emitido não é revogado imediatamente no logout e continua válido até expirar.
- Spring Security protege as rotas. `AccessControlService` aplica papel, ownership e escopo de gerente nos recursos.
- `CLIENTE`, `GERENTE` e `ADMINISTRADOR` são os papéis atuais; regras e matriz detalhadas estão em [`controle-acesso.md`](controle-acesso.md).

Os testes do backend cobrem cadastro, sessões de refresh, papéis e isolamento de recursos. Alterações de papel e atribuições de gerente geram eventos persistentes na mesma transação da mudança; `GET /api/admin/audit?limit=50` expõe até 200 eventos recentes somente a administradores. Isso cobre essas duas operações, não constitui auditoria de todas as ações administrativas nem uma interface de consulta.

---

## 4. Submissão e verificação do alvo

`POST /api/scans` recebe uma URL HTTP ou HTTPS. `ScanTarget` valida a entrada e preserva porta, caminho e query na URL executada. O `Scan` mantém `target_url` e `submitted_url` para distinguir alvo normalizado do texto enviado. O fragmento não é enviado ao servidor e é descartado. As regras completas estão em [`preservacao-url.md`](preservacao-url.md).

O estado inicial é `PENDING_VERIFICATION`. A API permite comprovar controle do hostname com um registro DNS TXT ou uma meta tag. Quando a prova confere, o estado muda para `QUEUED` e a API publica um aviso no Redis. O bypass fica condicionado à configuração de desenvolvimento.

Na verificação por meta tag, o backend usa o proxy de egress obrigatório, não segue redirecionamentos, aceita apenas resposta `200` com `text/html` ou `application/xhtml+xml` e lê no máximo 512 KiB. Se o proxy não estiver configurado, a verificação por meta tag falha fechada. A prova DNS TXT é atendida pelo serviço interno `backend-dns`, limitado a consultas TXT e sem rede pública direta; ele consulta Cloudflare DNS-over-HTTPS através do proxy `backend-egress`.

Uma solicitação só pode ser cancelada em `PENDING_VERIFICATION`. Não há cancelamento do Active Scan em execução.

---

## 5. Tarefas assíncronas e recuperação

PostgreSQL é a fonte durável do trabalho. `worker/scan_jobs.py` reivindica um scan com `FOR UPDATE SKIP LOCKED`, marca `RUNNING`, grava um token de posse, incrementa a tentativa e define lease e heartbeat. O worker atualiza o heartbeat durante a execução; uma tentativa cujo token ou lease deixou de ser válido não pode persistir o resultado.

Falhas recuperáveis são agendadas novamente até o limite configurável de três tentativas. Leases vencidos permitem recuperação depois de uma interrupção do worker. Um advisory lock do PostgreSQL mantém uma única execução usando a instância ZAP compartilhada. PDF e e-mail têm estados, leases e tentativas próprios, separados do estado do scan. A submissão tem limites configuráveis por proprietário e por solicitante (incluindo scans criados por gerente/administrador): padrão de 5 submissões/hora e 2 ativas por proprietário; 20 submissões/hora e 5 ativas por solicitante. Locks por usuário serializam a checagem concorrente. As variáveis `WEBSEC_SCAN_MAX_SUBMISSIONS_PER_HOUR_PER_OWNER`, `WEBSEC_SCAN_MAX_ACTIVE_PER_OWNER`, `WEBSEC_SCAN_MAX_SUBMISSIONS_PER_HOUR_PER_ACTOR` e `WEBSEC_SCAN_MAX_ACTIVE_PER_ACTOR` ajustam esses valores.

Redis usa `BRPOP` apenas para acordar o worker. O payload é uma dica não confiável; se Redis perder uma notificação, o worker volta a consultar as tarefas no banco após o timeout. A garantia é recuperação por estado durável e lease, não entrega única pelo Redis.

O ZAP roda em container sem rota direta para a Internet e não compartilha uma rede Docker com a API de negócio. Chamadas HTTP à API do ZAP têm deadline e a execução completa possui timeout configurável. As requisições de alvo passam pelo proxy, que limita portas, rejeita respostas DNS mistas ou especiais e conecta ao IP validado; esses controles também se aplicam quando o alvo responde com redirecionamento.

---

## 6. Resultados do ZAP, OWASP e CVSS

O worker executa Spider, Active Scan, aguarda o Passive Scan e normaliza os alertas retornados pelo ZAP. O Active Scan envia requisições de teste e pode modificar dados ou acionar funcionalidades no alvo. Deve ser usado somente com autorização explícita e, para validação, em staging ou fixtures controladas.

O parser conserva regra ZAP, CWE/WASC quando informados, URL afetada, método, parâmetro, evidência, confiança e recomendação. A categoria OWASP é mapeada apenas quando o ZAP fornece uma única tag oficial versionada `OWASP_2025_Axx` ou `OWASP_2021_Axx`; 2025 tem precedência quando as duas versões aparecem. Tags ausentes, desconhecidas ou ambíguas não viram categoria inventada; nesse caso, usa-se CWE/WASC ou `N/A`. O campo legado `cvss_score` recebe um valor fixo derivado do risco textual do ZAP e a interface/PDF o identificam como score aproximado ZAP, não como CVSS. Não há catálogo próprio de checks: sua definição depende de critérios de produto, evidência e limites aprovados.

CVSS 4.0 Base é uma avaliação humana separada: o serviço valida as 11 métricas, calcula o vetor, registra justificativa, autor, revisão e histórico. Findings sem avaliação permanecem não avaliados. O dado de avaliação não substitui a validação humana da evidência do ZAP.

Não há modelo nem serviço de IA no repositório. Uma capacidade de IA depende de requisito de produto próprio e critérios de aceitação; a designação de pessoas em Data/IA não representa uma entrega técnica existente.

---

## 7. Persistência e migrações

As entidades centrais são `User`, `Domain`, `Scan`, `Finding`, `Report`, sessões de refresh, desafios de verificação e avaliações CVSS. Exclusão de domínio/scan é lógica para preservar rastreabilidade. URLs normalizadas, tentativas, tokens de worker, leases, timestamps e códigos sanitizados de falha ficam registrados conforme a entidade.

As migrações SQL em `worker/migrations/` são numeradas, contíguas e protegidas por checksum. O serviço `migrate` as aplica transacionalmente antes da API/worker; o worker confere o histórico no início. Hibernate usa `ddl-auto: validate`, não altera o schema automaticamente. Mudanças em migrations já consumidas exigem nova migration.

Backup local antes de deploy existe no procedimento de produção. Cópia externa regular e teste recorrente de restauração do banco e dos PDFs ainda precisam de evidência operacional. Veja [`hospedagem.md`](hospedagem.md).

---

## 8. PDF e e-mail

Quando o scan conclui, é criado um job de relatório em estado próprio. O worker gera o PDF no volume compartilhado; leases e tentativas permitem recuperar falhas sem reverter `COMPLETED`. O backend libera o download autenticado somente após verificar ownership e o arquivo no diretório permitido.

E-mail é uma tarefa separada, com tentativas, lease e destinatário persistidos. A configuração fica desativada por padrão. MailHog/Mailpit validam o fluxo de captura em desenvolvimento/staging; isso não comprova entrega por SMTP externo. A edição de avaliação CVSS invalida e agenda nova geração do PDF para refletir a revisão atual.

---

## 9. Interface e API

O frontend é React + TypeScript + Vite + Tailwind. Há telas de autenticação, dashboard, cadastro/verificação do domínio, submissão, histórico paginado, comparação de scans, relatório/findings, download de PDF, conta e áreas gerenciais/administrativas. Os principais estados de carregamento, erro, vazio e feedback acessível estão implementados e possuem testes de componentes.

O CSS tem breakpoints para telas menores e há contenção para URLs/evidências longas. Um smoke visual em login e histórico, em 320, 375, 768, 1024 e 1440 px, não encontrou overflow horizontal e confirmou um único landmark principal. A revisão de todas as telas contra o Figma segue pendente; o repositório não contém link para o arquivo de design.

A API REST é documentada por Springdoc/OpenAPI. Os principais recursos incluem autenticação, domínios, verificação, scans, histórico, comparação, relatórios, entrega de e-mail, administração e avaliações CVSS. A especificação publicada pela aplicação é `/v3/api-docs`.

### Análise assistida por IA

`GET /api/ai/capability` informa se o recurso está habilitado. `POST /api/scans/{id}/ai-analysis` exige autenticação e o mesmo escopo de acesso da varredura, aceita somente scans `COMPLETED` e persiste uma resposta por scan e versão do prompt. A interface inicia a chamada apenas após ação explícita da pessoa usuária.

O backend chama a API Groq pelo proxy obrigatório `backend-egress`, usando por padrão `qwen/qwen3.8-27b`. O payload contém severidade ZAP, categoria, título, descrição, recomendação, CWE e WASC; omite domínio, URLs, parâmetros, evidência técnica, tokens e score. URLs, domínios qualificados, `localhost`, e-mails e IPv4/IPv6 encontrados nos campos também são removidos. Os maiores riscos ZAP entram primeiro; cada análise envia no máximo 10 achados para respeitar a cota de tokens do plano gratuito. A resposta é texto, apresentada sem renderização HTML, e nunca altera achados, severidade ou avaliação CVSS. O recurso fica desativado por padrão e requer `WEBSEC_AI_ENABLED`, `GROQ_API_KEY` e proxy de egress configurados.

Na verificação de 15/12/2026, o plano gratuito da Groq lista para esse modelo até 10 requisições/minuto, 100/dia, 8 mil tokens/minuto e 200 mil tokens/dia; cotas podem mudar. A Groq informa que inferências não são retidas por padrão, mas conteúdo pode ser registrado temporariamente por até 30 dias para confiabilidade ou investigação de abuso; controles de Zero Data Retention estão disponíveis na conta. O plano gratuito da Gemini API informa que usa conteúdo para melhoria de produtos. A chamada explícita, o cache por scan e o payload reduzido foram escolhidos para limitar custo e exposição. Fontes: [limites da Groq](https://console.groq.com/docs/rate-limits), [dados da Groq](https://console.groq.com/docs/your-data) e [preços/termos da Gemini API](https://ai.google.dev/gemini-api/docs/pricing).

---

## 10. CI, staging e deploy

O workflow [`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml) executa testes backend, frontend e worker, build do frontend e validação das composições/scripts. Pushes na `main` ou execução manual podem publicar imagens imutáveis por SHA no GHCR.

O deploy por SSH só é elegível com `DEPLOY_ENABLED=true`, canal compatível e `DEPLOY_SSH_READY=true`; existe também um caminho de autorização para pull pela VM. O arquivo do workflow comprova a capacidade configurada no repositório, não que credenciais, temporizador e VM estejam ativos. O corte operacional do relatório em 11/12/2026 registrava publicação manual de `55ddd47` e primeiro deploy automático ainda pendente. Consulte a documentação de hospedagem antes de declarar produção atualizada.

O workflow [`staging-e2e.yml`](../.github/workflows/staging-e2e.yml) sobe Compose descartável com ZAP real contra fixture local, executa fluxos integrados/browser e recuperação do worker, e publica resumos sanitizados como artefatos. Esse ambiente de staging é separado da prontidão de produção.

---

## 11. Observabilidade

`infra/prometheus.yml` aponta para `/actuator/prometheus`, mas o backend não possui Spring Boot Actuator configurado e o worker não expõe métricas Prometheus. Prometheus/Grafana são opcionais no Compose local e não estão na composição de produção. O workflow de monitoramento verifica frontend, rota protegida da API e `/version.txt`; não mede a saúde interna de PostgreSQL, Redis, worker, ZAP, geração de PDF ou SMTP.

Logo, há checagem externa de disponibilidade e versão, mas métricas completas, dashboards ativos e alertas operacionais ainda são parciais.

---

## 12. Pendências de arquitetura por risco

### P0 — Antes de liberar varreduras públicas

1. Implantar o proxy de egress e a topologia de redes desta branch na VM; confirmar que o ZAP não tem rota direta e que fixture controlada completa o scan via proxy. Testes unitários e Compose local não substituem a validação da rede em produção.
2. Manter scans públicos bloqueados até a implantação e validação do caminho de produção.
3. Provar alinhamento entre SHA testado, imagem publicada, imagem implantada e `/version.txt` servido.

### P1 — Confiabilidade e precisão

1. Definir checks próprios com evidência e limites, após aprovação dos critérios de produto.
2. Adicionar métricas da API/worker, idade de fila, leases, retries, duração de ZAP/PDF/e-mail e alertas.
3. Revisar quotas por alvo e carga com dados operacionais; os limites iniciais por proprietário/solicitante e os timeouts já estão configuráveis.
4. Consolidar backup externo e restauração testada de banco e PDFs.

### P2 — Produto e operação

1. Validar e-mail externo em ambiente controlado antes de habilitar destinatários reais.
2. Completar a revisão de acessibilidade e responsividade por tela e registrar comparação visual com o Figma.
3. Ampliar auditoria se outras operações administrativas forem adicionadas; alterações de papel e gerente já são registradas.
4. Revisar metodologia, escopo e legibilidade de PDFs curtos, extensos e com texto longo.

---

## Referências relacionadas

- [Requisitos de produto](requisitos.md)
- [Papéis e responsabilidades da equipe](equipe.md)
- [Controle de acesso](controle-acesso.md)
- [Preservação da URL de scan](preservacao-url.md)
- [Hospedagem e operação](hospedagem.md)
- [Workflow de staging](github-actions-staging.md)
