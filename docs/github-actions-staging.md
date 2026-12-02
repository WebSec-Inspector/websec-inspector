# Staging gratuito sem cartão

## Decisão

Para este repositório, a alternativa sem cartão que preserva o projeto inteiro é
um staging efêmero em um runner Linux do GitHub Actions. O workflow
`.github/workflows/staging-e2e.yml` sobe o mesmo Docker Compose do projeto,
incluindo PostgreSQL, Redis, backend Spring Boot, frontend, worker, OWASP ZAP e
MailHog. O runner tem recursos suficientes para executar o fluxo com ZAP real e
é descartado ao final da execução.

Esse desenho é adequado para QA, demonstração e validação de release. Não é uma
VM pública permanente: o endereço deixa de existir quando o job termina, os
volumes são efêmeros e não há garantia de uptime. Para publicar uma aplicação
24/7, ainda é necessário um provedor com compute e armazenamento persistentes.

## Por que não um PaaS gratuito comum

O stack precisa de mais de um processo de longa duração, uma fila Redis, um
PostgreSQL persistente, diretório de relatórios e memória suficiente para ZAP.
O free tier do Render não mantém workers e discos persistentes gratuitamente e
o PostgreSQL gratuito expira; Northflank anuncia Sandbox sem cartão na página
de preços, mas a documentação de billing informa que é necessário adicionar um
método de pagamento para criar recursos. Portanto, esses serviços não atendem
simultaneamente ao requisito “sem cartão” e ao suporte integral do projeto.

## Executar o staging

1. Abra **Actions → Staging E2E → Run workflow** no repositório público.
2. Aguarde os jobs `local-flow` e `worker-recovery`.
3. Baixe o artefato `staging-e2e-evidence` para consultar os JSONs sanitizados.
4. O job encerra os containers no `always`, sem deixar dados persistentes.

O workflow usa `WORKER_LEASE_SECONDS=60`, igual à configuração padrão, para que
uma chamada lenta ao ZAP não produza uma falsa perda de lease. O ensaio de queda
aguarda essa expiração dentro do timeout do job. O alvo do ZAP é um fixture
criado pelo próprio job, nunca um domínio externo.

## Compartilhar temporariamente

Se for necessário abrir a interface para uma revisão manual enquanto o runner
estiver ativo, o serviço Caddy pode ser iniciado pelo overlay:

```bash
docker compose -f docker-compose.yml -f infra/staging/compose.yml --profile staging up -d --build
```

Em uma máquina ou runner com `cloudflared`, um Quick Tunnel pode expor a porta
8088 sem conta, domínio ou cartão:

```bash
cloudflared tunnel --url http://127.0.0.1:8088
```

O endereço `trycloudflare.com` é aleatório e válido somente enquanto o processo
estiver ativo. Quick Tunnels são para testes e desenvolvimento, não substituem
uma publicação permanente.

## Requisitos de segurança

- O workflow nunca recebe credenciais de produção, chaves SSH ou dumps.
- O fixture de QA é local e descartável; a suíte recusa alvos externos.
- Portas de PostgreSQL, Redis, ZAP e MailHog não são encaminhadas pelo Caddy.
- Os artefatos não contêm JWT, senhas ou tokens de propriedade.
- O overlay é separado da composição de produção; não usar seus valores como
  configuração de uma VM pública.
