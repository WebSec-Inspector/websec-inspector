# Migrações versionadas e operação

O serviço `migrate` executa os SQLs imutáveis de `worker/migrations`, usando o driver PostgreSQL já existente na imagem do worker. O histórico `websec_schema_history` registra versão e SHA-256. Um lock transacional serializa execuções. Bootstrap, upgrades e histórico usam uma única transação; falha reverte tudo. Novas mudanças exigem novo arquivo numerado, sem BEGIN/COMMIT e sem comandos incompatíveis com transação.

Foi escolhido esse executável compartilhado em vez de introduzir Flyway e uma segunda imagem: backend e worker usam o mesmo schema, e o projeto já possui as migrações SQL e psycopg2. O backend passa a validar o schema em vez de alterá-lo; o worker verifica o histórico antes de consumir a fila.

## Banco novo

`docker compose up --build` inicia o banco e aguarda `migrate` antes do backend. O worker só consome após conferir a versão. Em produção o deploy baixa as imagens e faz backup do ambiente existente antes de parar backend/worker e executar a migração.

## Primeira adoção de banco existente

1. Fazer inventário do schema e backup validado, incluindo teste de restauração em banco separado. Preservar o dump anterior ao deploy.
2. Conferir se as cinco tabelas e colunas básicas correspondem à aplicação. Tabelas adicionais ou schema parcial bloqueiam a adoção, mesmo com a opção explícita. A validação final também exige tipos, tamanhos, nulabilidade, identidade e chaves primárias/únicas/estrangeiras compatíveis. O inventário manual de dados e constraints adicionais continua necessário.
3. Definir `SCHEMA_ADOPT_LEGACY=true` apenas para a primeira execução auditada. Não há baseline automático. Nunca usar isso para aceitar um schema desconhecido.
4. Executar a versão candidata primeiro em staging restaurado. Conferir contas, tokens e achados antes/depois e o funcionamento do backend com ddl-auto=validate.
5. Após sucesso, voltar `SCHEMA_ADOPT_LEGACY=false`. Essa flag não ignora checksum, versão futura ou gaps de histórico.

SQLs históricos de `infra/migrations` continuam disponíveis para referência e instalações antigas. Depois da adoção, não executá-los como substituto do histórico versionado.

## Compatibilidade de domínio (CHECK)

Tipos, nulabilidade e chaves não bastam: os incidentes de `users_role_check` e `findings_severity_check` ocorreram com o HTTP saudável enquanto um CHECK histórico rejeitava gravações válidas. Por isso a validação final (`migrate`, `--check` no início do worker e `--preflight` do deploy) também exige, para cada coluna abaixo, **exatamente um** CHECK que referencie a coluna, de coluna única, validado (sem `NOT VALID`), na forma `coluna IN (...)` (como o PostgreSQL a apresenta: `(coluna)::text = ANY (ARRAY[...])`) e com exatamente estes valores, sem repetição. `NOT IN`, função sobre a coluna ou CHECK de várias colunas que inclua a coluna também bloqueiam:

| Coluna | Valores aceitos |
|---|---|
| `users.role` | CLIENTE, GERENTE, ADMINISTRADOR |
| `findings.severity` | LOW, MEDIUM, HIGH, CRITICAL, INFORMATIONAL |
| `scans.status` | PENDING_VERIFICATION, QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED |
| `reports.status` | PENDING, GENERATING, READY, FAILED |
| `reports.email_status` | NOT_REQUESTED, PENDING, SENDING, SENT, FAILED |

CHECK ausente aceita estados inválidos; CHECK extra ou antigo rejeita gravações atuais. Os dois casos bloqueiam a ativação com `Incompatible schema check: <tabela>.<coluna>`, sem gravar histórico. Uma migração que altere esses domínios deve atualizar `EXPECTED_CHECKS` em `worker/schema_migrations.py` no mesmo PR.

Recuperação: inventariar com `SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='<tabela>'::regclass AND contype='c'`, conferir se os dados atuais respeitam o domínio esperado e corrigir o CHECK numa nova migração versionada (ou em manutenção coordenada, com backup), nunca editando SQL já aplicado.

## Falha e recuperação

- Antes de invocar o migrador: o deploy pode restaurar as imagens anteriores. Uma vez invocado, um erro de transporte pode ocultar um commit; o rollback automático passa a ser bloqueado mesmo quando o cliente retorna erro. A transação SQL em si reverte alterações em caso de erro de SQL.
- Depois do commit: a volta automática para imagens antigas é bloqueada de forma conservadora, mesmo se a execução foi no-op. Backend/worker ficam parados para evitar acesso incompatível. A revisão anterior em `.release.env` é um registro da última liberação verificada, não prova de que continua ativa.
- Recuperar usando uma imagem compatível com o schema ou restaurar o backup em manutenção, com procedimento coordenado. Nunca fazer downgrade de schema nem restaurar dados automaticamente.
- `.release.env` e `current` só são atualizados após a verificação da nova revisão. Backup, mensagens operacionais e log do job de migração permitem identificar a tentativa falha.

## Validação

`python -m unittest discover -s worker/tests -v` com `TEST_POSTGRES_DSN` em PostgreSQL descartável; `python -m unittest discover -s infra/production/tests -v` em Linux. Cobrem banco vazio, adoção explícita, preservação, constraints históricas, rollback, checksum, ordem de deploy e bloqueio de rollback após migração. Também cobrem CHECK antigo, extra, ausente ou `NOT VALID` bloqueando `--check`, preflight e `migrate` sem gravar histórico, e migração repetida sobre banco populado sem alterar linhas, histórico nem constraints.

Refs #69, #47. Não aplicar esta mudança diretamente em produção antes da revisão e validação em staging.
