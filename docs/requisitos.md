# WebSec Inspector — Documento de Requisitos

**Atualizado em:** 14/12/2026

**Base comparativa:** `main` em `2d2dbe9`; o estado descrito inclui as alterações desta branch em 14/12/2026, ainda sem publicação em produção.

Os estados abaixo distinguem código integrado, validação automatizada e prontidão operacional. Uma publicação de imagem, um job de CI verde e um deploy confirmado são evidências diferentes.

Este documento registra os requisitos do produto e separa requisito de estado atual de implementação.

---

## 1. Visão do produto

O WebSec Inspector é uma plataforma destinada à avaliação automatizada de segurança de aplicações web autorizadas.

O usuário submete um alvo, comprova controle sobre o domínio e, somente então, o sistema enfileira uma varredura executada de forma assíncrona por um worker isolado.

O resultado é composto por achados de segurança, classificação de risco, recomendações e relatório técnico.

---

## 2. Princípios de escopo

### Dentro do escopo

- autenticação de usuários;
- submissão de alvos web;
- verificação de propriedade do domínio;
- processamento assíncrono;
- integração com OWASP ZAP;
- persistência dos resultados;
- geração de relatório;
- envio de relatório por e-mail;
- histórico de scans;
- avaliação manual CVSS-B 4.0 com histórico;
- análise assistida por IA, sob demanda, para orientar a leitura e correção dos achados;
- histórico paginado e comparação conservadora de varreduras;
- geração e download autorizado de relatórios PDF;
- painéis principal e administrativo;
- observabilidade e operação como frentes de estabilização.

### Fora do escopo

- exploração destrutiva de vulnerabilidades;
- testes destinados a causar indisponibilidade;
- varredura arbitrária de infraestrutura não autorizada;
- exploração pós-descoberta;
- multi-tenant empresarial avançado neste ciclo.

---

## 3. Estado dos requisitos

| Status | Definição |
|---|---|
| Implementado | Existe comportamento correspondente no código integrado. |
| Validado | Existe execução automatizada identificável para o cenário e ambiente citados. |
| Parcial | O fluxo existe, mas há cobertura, configuração ou validação operacional pendente. |
| Pendente | Não existe implementação ou evidência suficiente no recorte consultado. |

---

## 4. Requisitos funcionais

| ID | Requisito | Estado | Observação |
|---|---|---|---|
| RF01 | Cadastrar, autenticar e encerrar sessões de usuário. | Implementado | Access JWT curto e refresh opaco rotativo; logout/replay revogam a família de refresh. JWT já emitido permanece válido até expirar. |
| RF02 | Submeter URL preservando alvo executado e texto original. | Implementado | A URL normalizada mantém porta, caminho e query; `target_url` e `submitted_url` são persistidos. |
| RF03 | Comprovar controle do hostname antes de colocar o scan em fila. | Implementado | DNS TXT ou meta tag; a verificação HTTP usa o proxy obrigatório, sem redirects e com corpo limitado. |
| RF04 | Executar Spider e Active Scan pelo OWASP ZAP em alvo autorizado. | Validado em staging | E2E usa fixture local descartável pela rota do proxy; varredura ativa exige autorização e pode afetar o alvo. A composição atual ainda precisa ser implantada em produção. |
| RF05 | Executar checks próprios além do ZAP. | Pendente | Não há catálogo customizado integrado e validado. |
| RF06 | Registrar avaliação CVSS-B 4.0. | Parcial | As 11 métricas, vetor, justificativa, autoria e histórico são persistidos; depende de avaliação humana e não cobre todos os findings. O risco textual ZAP continua separado. |
| RF07 | Consultar histórico por domínio com paginação e filtros. | Implementado | API e interface respeitam ownership e escopo gerencial. |
| RF08 | Comparar duas varreduras concluídas do mesmo domínio. | Implementado | A comparação é conservadora; ausência de identidade suficiente não é tratada automaticamente como correção. |
| RF09 | Gerar, persistir e baixar PDF com autorização. | Implementado | Jobs, leases, retries e estado do PDF são independentes do estado concluído do scan. |
| RF10 | Solicitar entrega do PDF por e-mail. | Parcial | Há fila e histórico de tentativas; Mailpit é usado em teste e o provedor externo não foi comprovado. A configuração pode permanecer desativada. |
| RF11 | Administrar usuários, papéis e indicadores. | Parcial | Painel e endpoints estão integrados; algumas telas são somente leitura. Alterações de papel e gerente agora têm eventos de auditoria persistentes e consulta administrativa limitada. |
| RF12 | Processar scans de forma assíncrona e recuperável. | Validado em staging | PostgreSQL mantém o trabalho durável; Redis notifica o worker; leases, fencing token e até três tentativas permitem recuperação. |
| RF13 | Cancelar uma solicitação ainda não enfileirada. | Implementado | O cancelamento é limitado ao estado `PENDING_VERIFICATION`. |
| RF14 | Solicitar análise assistida dos achados de uma varredura concluída. | Parcial | Endpoint autenticado, cache por varredura, limites de entrada, sanitização e testes com API simulada implementados. A chave Groq é externa e o fluxo real depende de configuração e validação em staging. A resposta é consultiva e não modifica achados, severidade ZAP ou CVSS. |

---

## 5. Requisitos não funcionais

| ID | Requisito | Estado | Observação |
|---|---|---|---|
| RNF01 | Proteger endpoints e dados por autenticação, papel e ownership. | Implementado | Há testes de cliente, gerente, administrador e isolamento entre contas; a revogação imediata de access JWT não é oferecida. |
| RNF02 | Isolar worker e scanner em containers e restringir sua rede. | Implementado no Compose | ZAP não compartilha a rede da API e não tem saída direta. O tráfego de alvo segue pelo proxy de egress; a topologia ainda não está comprovada na VM de produção. |
| RNF03 | Manter trabalho recuperável sem depender de entrega única do Redis. | Validado em staging | O banco é a fonte durável; Redis funciona como notificação. |
| RNF04 | Coletar métricas, dashboards e alertas operacionais. | Parcial | Prometheus/Grafana estão preparados para uso local; métricas completas de API/worker e alertas não foram evidenciados. |
| RNF05 | Automatizar CI, publicação e deploy com alinhamento de release. | Parcial | CI e staging E2E existem; o deploy em produção depende de variáveis, credenciais e ativação do canal, e não estava comprovado automaticamente na revisão de 11/12/2026. |
| RNF06 | Documentar API com OpenAPI/Swagger. | Implementado | Springdoc está configurado. |
| RNF07 | Manter a interface responsiva e acessível. | Parcial | Há estados de carregamento/erro/vazio e testes de teclado/ARIA. Smoke visual em login e histórico, em 320, 375, 768, 1024 e 1440 px, não encontrou overflow horizontal; cobertura de todas as telas e paridade com o Figma ainda não estão comprovadas. |
| RNF08 | Não enfileirar scan sem prova de controle do domínio e impedir acesso a destinos internos. | Implementado no código/Compose | A transição para `QUEUED` exige verificação, exceto bypass autorizado em ambiente de desenvolvimento. A API e o ZAP usam proxy fail-closed; a liberação pública depende de implantação e teste na VM. |
| RNF09 | Restringir cada recurso ao proprietário e ao escopo gerencial autorizado. | Implementado | Regras de acesso e testes cobrem os principais recursos e papéis. |
| RNF10 | Versionar e validar o schema do banco. | Implementado | Migrations SQL imutáveis com checksum; Hibernate usa `ddl-auto: validate`. Backup externo e teste recorrente de restauração ainda precisam de evidência operacional. |

---

## 6. Requisitos de segurança

### RF-S01 — Autorização do alvo

Nenhuma varredura deve ser enviada ao worker antes da comprovação de controle do domínio.

### RF-S02 — Autenticação

Endpoints protegidos devem exigir JWT válido.

### RF-S03 — Ownership

Usuários devem acessar somente:

- seus próprios domínios;
- seus próprios scans;
- seus próprios findings;
- seus próprios relatórios.

Operações administrativas deverão utilizar autorização específica por papel.

### RF-S04 — Execução isolada

A ferramenta de scanning deve permanecer separada da API de negócio.

### RF-S05 — Natureza não destrutiva

O Active Scan do ZAP envia requisições de teste e pode modificar dados ou acionar funcionalidades. O produto deve limitar a execução a alvos sob autorização e priorizar fixtures ou staging controlados; não deve prometer que toda varredura é inofensiva.

### RF-S06 — Política de saída do scanner

O Compose separa ZAP e API do serviço de proxy e da rede de saída. O proxy verifica todas as respostas DNS, rejeita endereços não globais, reservados e especiais, permite somente portas web definidas, conecta ao IP validado e trata redirects pelo mesmo caminho. A verificação por meta tag não segue redirects e limita o corpo. Testes unitários cobrem IPv4/IPv6, respostas DNS mistas, endereços especiais, portas e exceções do fixture local. Scans públicos permanecem bloqueados até implantação e validação desse caminho na VM.

### RF-S07 — Limites de execução

Há limites configuráveis de submissão por hora e scans ativos por proprietário e por solicitante (20/hora e 5 ativos por gerente/administrador, 5/hora e 2 ativos por proprietário, por padrão). Locks transacionais serializam a checagem. Timeouts do ZAP e da chamada à API também são configuráveis. O limite por domínio/alvo e ajuste com dados de produção continuam pendentes.

---

## 7. Requisitos de dados

### Usuário

Deve possuir:

- identificação;
- nome;
- e-mail único;
- senha armazenada como hash;
- papel;
- data de criação.

### Domínio

Deve possuir:

- usuário proprietário;
- hostname;
- token de verificação;
- data de verificação.

### Scan

Deve possuir:

- domínio;
- `target_url` normalizada efetivamente executada;
- `submitted_url` original, quando disponível;
- estado e timestamps;
- contador de tentativas, token do worker, heartbeat e lease.

Estados atuais:

```text
PENDING_VERIFICATION
QUEUED
RUNNING
COMPLETED
FAILED
CANCELLED
```

### Finding

Deve possuir:

- scan;
- identificação/categoria;
- regra ZAP, CWE/WASC quando fornecidos e evidência técnica;
- URL afetada, método e parâmetro quando disponíveis;
- severidade/score aproximado do risco ZAP, separados de CVSS;
- recomendação.

Avaliações CVSS-B 4.0 são registros humanos versionados, com vetor e justificativa; finding sem avaliação permanece explicitamente não avaliado.

---

## 8. Requisitos de relatório

O PDF atual persiste em estado próprio, tem download autenticado e pode ser reemitido sem alterar o estado `COMPLETED` do scan. O conteúdo inclui identificação do alvo, resumo, achados, evidências técnicas e avaliação CVSS quando existente.

A evolução do relatório deve incluir metodologia, escopo, versão do scanner e histórico CVSS de forma legível, além de validação visual para relatórios curtos, extensos e com campos longos. A aceitação de SMTP não deve ser apresentada como confirmação de entrega na caixa do destinatário.

O contrato de produto continua exigindo:

- identificação do alvo;
- data da análise;
- resumo executivo;
- quantidade de achados;
- distribuição por severidade;
- identificação dos achados;
- evidências;
- classificação;
- recomendações;
- informações suficientes para auditoria da execução.

A versão atual atende à geração e entrega autenticada do PDF; metodologia, escopo detalhado, versão do scanner e apresentação completa do histórico CVSS continuam no backlog.

---

## 9. Critérios de aceitação gerais

1. A história deve registrar escopo, responsável, critérios de aceite, dependências e evidência esperada.
2. Endpoints devem estar documentados no OpenAPI.
3. Scan só pode entrar em `QUEUED` após verificação ou bypass explicitamente autorizado.
4. Testes negativos devem cobrir ownership, perfis e acesso fora do escopo.
5. Falhas recuperáveis devem respeitar lease/token e não aceitar conclusão de worker obsoleto.
6. Falhas de PDF ou e-mail não podem apagar nem reverter scan concluído.
7. Egress, redirects e destinos privados devem ser testados com fixtures controladas.
8. Relatório, entrega de e-mail e scan devem expor estados separados.
9. Funcionalidade marcada como implementada deve ter evidência de código; funcionalidade validada deve indicar workflow, SHA e ambiente.

---

## 10. Critérios de pronto do ciclo

Uma história somente deve ser considerada concluída quando:

- código implementado;
- fluxo integrado;
- tratamento de erro mínimo;
- teste correspondente e execução identificável quando aplicável;
- documentação atualizada;
- critério de aceitação demonstrável;
- status atualizado no GitHub Projects.

---

## 11. Priorização de estabilização

O estado de execução, responsável e issue devem permanecer no GitHub Projects. A ordem técnica abaixo segue os riscos evidenciados no corte de 14/12/2026.

### P0 — Segurança, dados e release confiável

- implantar e validar em produção a política de egress implementada nesta branch contra redirects, IPv4/IPv6 privados/especiais, respostas DNS mistas e portas fora do escopo;
- provar paridade entre SHA testado, publicado no GHCR, implantado e servido em `/version.txt`;
- concluir primeiro deploy automático e confirmar health da stack sem habilitar scan antes dos controles de alvo;
- manter regressão de acesso/refresh e testar backup, restauração do banco e recuperação dos PDFs.

### P1 — Precisão e operação

- definir checks próprios com evidência, pré-condições e limites aprovados pelo produto;
- adicionar métricas da API e worker, idade da fila, leases expirados, retries, duração de ZAP/PDF/e-mail e alertas;
- revisar quotas por alvo e operação com dados reais; os limites iniciais por proprietário/solicitante e timeouts já estão implementados;
- preservar o estado não avaliado e melhorar revisão humana de falsos positivos.

### P2 — Entrega de produto

- validar SMTP externo em ambiente controlado;
- definir retenção, backup externo e limpeza auditável de PDFs;
- revisar metodologia e legibilidade do PDF em diferentes tamanhos;
- comparar interface com Figma por fluxo, validar mobile e registrar estados de erro/vazio/carregamento.

### P3 — Evolução

- planejar escala com instância ZAP dedicada por worker ou pool isolado;
- ampliar a trilha administrativa para novas operações quando forem incorporadas;
- expandir teste de carga, falhas prolongadas e restauração;
- manter requisitos, arquitetura, operação e exemplos alinhados ao código.

As regras atuais para perfis Cliente, Gerente e Administrador estão em [`controle-acesso.md`](controle-acesso.md). A análise assistida por IA é uma capacidade aprovada e implementada sob demanda; depende de habilitação e credencial externa para uso. A avaliação CVSS, severidade ZAP e decisões de correção permanecem sob responsabilidade humana.
