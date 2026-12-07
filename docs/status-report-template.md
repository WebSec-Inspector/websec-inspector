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

- Produto/PO (referência funcional):
- QA (responsabilidade funcional):
- Operação/Infra (responsabilidade funcional):
- Executor das atividades deste ciclo: Jaçanã Ferreira da Silva

Os papéis acima identificam referências funcionais do projeto. Não indicam
delegação ou transferência das atividades deste ciclo.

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
