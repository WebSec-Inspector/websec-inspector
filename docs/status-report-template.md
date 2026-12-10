# WebSec Inspector — Status Report

- Data/hora UTC:
- Ambiente:
- Executor desta validação: Jaçanã Ferreira da Silva
- Commit aprovado esperado:
- `workflow_commit_sha` (workflow que produziu a evidência):
- `deployed_commit_sha` (`/version.txt` do ambiente):
- `e2e_tested_sha` (SHA testado pelo Staging E2E):
- Alinhamento de versão: `ALINHADO` | `DIVERGENTE` | `NÃO VERIFICADO`
- Evidência usada para comparar os SHAs:

## Monitoramento

- Run ID e link:
- Data/hora UTC:
- Resultado:
- Frontend (HTTP):
- Backend (rota protegida sem autenticação):
- `/version.txt`:
- O que o smoke test comprova:
- Limitações do smoke test:

## E2E integrado

- Run ID e link:
- Data/hora UTC:
- `workflow_commit_sha`:
- `e2e_tested_sha`:
- Resultado:
- Etapas comprovadas (UI, verificação, scan, ZAP, PDF, recuperação):
- Artefato sanitizado e link:
- Teardown do ambiente efêmero:

## Demonstração

- Issue e ambiente:
- Data/hora UTC:
- SHA aprovado:
- SHA servido em `/version.txt`:
- Alinhamento: `ALINHADO` | `DIVERGENTE` | `NÃO VERIFICADO`
- Scan ID:
- Estados observados:
- Conta descartável/autorização validada (sem registrar endereço ou senha):
- PDF disponível e assinatura validada:
- Evidências sanitizadas:
- Roteiro de repetição e limpeza:

## Responsabilidades por frente

- Fonte dos responsáveis funcionais (ex.: `docs/equipe.md`):
- Produto/PM/PO — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Arquitetura/Tech Lead — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Back-end — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Front-end — responsável nominal, colaboradores e links para issues/PRs/atividades:
- UX/UI — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Segurança/OWASP/CVSS — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Dados/IA — responsável nominal, colaboradores e links para issues/PRs/atividades:
- QA — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Operação/Infra/DevOps — responsável nominal, colaboradores e links para issues/PRs/atividades:
- Executor das atividades deste ciclo: Jaçanã Ferreira da Silva

Identifique os responsáveis nominais conforme a fonte da equipe e vincule cada
frente a atividades, issues ou PRs verificáveis. Diferencie uma atribuição
registrada no GitHub de uma referência contextual; declare quando não houver
registro de atribuição ou evidência de execução individual. Não infira autoria.

## Divergências, riscos e itens não verificados

-

## Limites das evidências

- O monitoramento verifica disponibilidade do frontend, uma resposta do
  backend protegido sem autenticação e `/version.txt`. Ele não verifica a
  saúde do PostgreSQL, Redis, worker, fila, ZAP, execução de scan ou PDF.
- Um E2E verde comprova o SHA e o ambiente efêmero daquela execução; não
  comprova disponibilidade contínua.
- O alvo do E2E é um fixture local descartável; não é um site externo nem uma
  auditoria do WebSec Inspector.
- Registre `NÃO VERIFICADO` quando faltar evidência. Não deduza alinhamento de
  versão pela proximidade de horários ou pela cor verde de outro workflow.
