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
4. Testar, a partir de uma origem compatível com o runner, conectividade TCP e autenticação com a chave pública correspondente a `DEPLOY_SSH_KEY`. Conferir também `DEPLOY_KNOWN_HOSTS`; não desativar a verificação estrita de host.
5. No GitHub Actions, ambiente `production`, manter `DEPLOY_HOST` e `DEPLOY_USER` corretos e definir `DEPLOY_SSH_READY=true` somente depois do teste de conexão e autenticação. No nível do repositório, habilitar `DEPLOY_ENABLED=true` quando a VM estiver preparada.
6. Executar novamente o workflow `CI/CD` na branch `main`. Conferir o job `CD - Production VM`, o health check definido pelo script de deploy e o estado dos serviços na VM. Se falhar, usar o novo log para corrigir a causa antes de confirmar readiness.

## Situação

Este registro documenta o diagnóstico e o procedimento. A conectividade da VM precisa ser restaurada no provedor/ambiente de produção; o workflow não deve ser marcado como pronto até que o SSH esteja acessível e autenticado.
