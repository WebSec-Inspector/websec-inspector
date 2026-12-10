# Incidente: deploy de production indisponível por SSH

## Resumo

O job `CD - Production VM` falhou ao tentar conectar à VM de produção `52.14.137.110` pela porta TCP 22. O log do GitHub Actions registrou `ssh: connect to host 52.14.137.110 port 22: Connection timed out` (run `47251406564`, job `144769621074`). A validação, os testes, o build e a publicação das imagens no GHCR terminaram com sucesso antes da etapa de deploy.

Uma verificação externa adicional também não conseguiu estabelecer conexão TCP com `52.14.137.110:22`. Isso aponta para VM desligada/indisponível, serviço SSH parado ou regra de rede/firewall que não permite a origem dos runners; o timeout por si só não distingue essas causas.

## Proteção atual

O workflow `CI/CD` condiciona o deploy a `DEPLOY_ENABLED=true` e `DEPLOY_SSH_READY=true`. Essa confirmação explícita evita tentativas automáticas enquanto o SSH não estiver validado. Com a proteção desligada, o job de produção aparece como ignorado (`skipped`), enquanto CI e publicação de imagens podem continuar verdes. Os runs antigos com falha permanecem no histórico.

## Processo para restaurar e validar

1. No provedor da VM, confirmar que a instância está ligada, saudável e com o endereço público `52.14.137.110` associado.
2. Verificar regras de entrada da rede e do firewall do sistema operacional. Permitir TCP/22 a partir das origens usadas pelo GitHub Actions, conforme a política de segurança do ambiente. Se runners hospedados não puderem ser autorizados com segurança, usar um runner self-hosted ou um canal de deploy privado aprovado.
3. Acessando pelo console do provedor, confirmar que o daemon SSH está ativo e escutando na porta esperada; revisar logs do SSH e regras locais (`ufw`/`iptables` ou equivalentes).
4. Preparar uma conta dedicada para o Actions na nova EC2. A instalação atual foi feita em `/opt/websec-inspector/source`, com o Compose em `source/infra/production`. O workflow espera o usuário configurado em `DEPLOY_USER`, acesso ao Docker, permissão de escrita em `/opt/websec-inspector/releases` e configuração da aplicação em `/opt/websec-inspector/.env`. Confirmar esses pré-requisitos usando a conta de deploy. Atualizar a chave autorizada e validar a chave pública do host por um canal confiável antes de atualizar `DEPLOY_KNOWN_HOSTS`. Testar conexão e autenticação a partir de uma origem compatível com o runner.
5. Antes do primeiro deploy, conferir o projeto Compose e os volumes ativos da instalação atual. Planejar e validar o backup do PostgreSQL e dos relatórios, quando existentes, sem presumir que os metadados de release ou o container worker já existam. Confirmar que o deploy reutiliza os volumes previstos e considera o esquema do banco atual.
6. Validar a transição em uma cópia restaurada do banco de produção antes de promover a versão. O deploy seleciona `caddy` e suas dependências, que incluem a migração, o backend e o frontend. O script mantém worker e ZAP parados, faz backup dos relatórios pelo volume montado no backend e verifica o bloqueio de gravação nas rotas de varredura antes de registrar a nova revisão. Manter `DEPLOY_SSH_READY` desativado até validar o canal SSH, a migração e a transição.
7. Após validar o acesso, a configuração e a transição, conferir `DEPLOY_HOST` e `DEPLOY_USER` no ambiente `production` e habilitar `DEPLOY_SSH_READY=true` e `DEPLOY_ENABLED=true` conforme a configuração do workflow. Executar o `CI/CD` na `main`.
8. Confirmar que `CD - Production VM` terminou com sucesso, que `/version.txt` retorna o SHA completo do commit implantado e que o painel e a API respondem via HTTPS. Conferir a saúde do PostgreSQL, a conclusão das migrações e a configuração de bloqueio de varreduras. Registrar o link da execução e o SHA validado. Em caso de falha, desativar a prontidão do SSH e investigar o novo log antes de tentar novamente.

## Situação

Este registro documenta o diagnóstico e o procedimento. A conectividade da VM precisa ser restaurada no provedor/ambiente de produção; o workflow não deve ser marcado como pronto até que o SSH esteja acessível e autenticado.
