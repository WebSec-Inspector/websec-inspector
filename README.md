# <img src="frontend/public/websec-logo.svg" width="72" alt="Logo do WebSec Inspector" /> WebSec Inspector

**Fábrica de Software 2026.2 — UTFPR — Time 5**

Plataforma web para avaliação automatizada de segurança de aplicações acessíveis por HTTP/HTTPS. O alvo precisa passar por uma verificação de controle do domínio antes que a análise seja colocada em fila. As varreduras são executadas de forma assíncrona por um worker isolado, utilizando OWASP ZAP.

O Active Scan envia requisições de teste e pode alterar dados ou acionar funcionalidades do alvo. Use somente sistemas sob autorização explícita, preferencialmente staging ou fixtures controladas. A prova do domínio não substitui a política de saída de rede do scanner.

As regras de perfis, ownership, escopo gerencial, endpoints administrativos e bypass de desenvolvimento estão documentadas em [`docs/controle-acesso.md`](docs/controle-acesso.md).

## Aplicação hospedada na AWS

**Acesse: [WebSec Inspector](https://52-14-137-110.sslip.io/login)**

A aplicação está publicada em uma instância Amazon EC2 com Ubuntu e Docker Compose.
O Caddy fornece HTTPS e encaminha as requisições para o frontend e a API;
PostgreSQL, Redis, OWASP ZAP, worker e Mailpit permanecem na rede interna dos containers.
Para utilizar a versão hospedada, abra o link e crie sua conta pelo site.

O GitHub Actions executa testes e validações e publica imagens no GitHub Container
Registry. Publicação de imagem e deploy são etapas separadas: o job de produção
depende das variáveis, credenciais e do canal de deploy configurados no GitHub.
Confira `/version.txt` para identificar o commit realmente servido. Na revisão
operacional de 11/12/2026, a versão pública `55ddd47` havia sido publicada
manualmente; o primeiro deploy automático ainda aguardava acesso de leitura ao
GHCR e ativação do temporizador. As varreduras públicas permaneciam bloqueadas.
A infraestrutura utiliza créditos temporários do plano gratuito da AWS; a continuidade
da hospedagem depende da disponibilidade desses créditos. O endereço pode mudar
se a instância for parada e iniciada novamente.

Para uma alternativa sem cartão de crédito, o repositório também oferece um
staging efêmero em GitHub Actions que executa o stack completo com Docker Compose,
ZAP real e recuperação do worker. Veja [staging gratuito sem cartão](docs/github-actions-staging.md).

Veja também a [documentação da hospedagem e do CI/CD](docs/hospedagem.md).

## Tecnologias

| Camada | Tecnologias |
|---|---|
| Frontend | React, TypeScript, Vite, TailwindCSS |
| Backend | Java 17, Spring Boot 3.3.2, Spring Security, JWT |
| Persistência | PostgreSQL, Spring Data JPA |
| Processamento | Python, Redis |
| Segurança | OWASP ZAP, proxy HTTP/CONNECT de egress |
| Análise assistida | Groq API (`qwen/qwen3.8-27b`), opcional e sob demanda |
| Relatórios | ReportLab; MailHog/Mailpit para testes SMTP |
| API | REST, OpenAPI/Swagger |
| Infraestrutura | Docker, Docker Compose |
| Observabilidade | Prometheus/Grafana opcionais; métricas e alertas de produção parciais |

## Estrutura do projeto

```text
websec-inspector/
├── backend/              # API Spring Boot
├── frontend/             # aplicação React/TypeScript
├── worker/               # processamento assíncrono, ZAP e relatórios
├── infra/                # configurações de infraestrutura
├── docs/                 # documentação técnica e requisitos
├── docker-compose.yml    # ambiente completo de desenvolvimento
└── README.md
```

## Como executar

**Tutorial de instalação em vídeo:** [assistir no YouTube](https://www.youtube.com/watch?v=Q9iMTkskniA).

### 1. Pré-requisitos

É necessário estar habilitado a virtualização na BIOS. O projeto é executado pelo Docker Compose. Não é necessário instalar Java, Node.js, Python, PostgreSQL, Redis ou OWASP ZAP separadamente para o ambiente definido neste repositório: esses componentes são fornecidos pelos próprios containers e imagens do `docker-compose.yml`.

#### Windows

Instale o **Docker Desktop** e utilize o backend **WSL 2**, que é o backend recomendado pelo Docker para a maioria das instalações Windows. O WSL deve estar habilitado e atualizado. Em uma janela do PowerShell, é possível verificar a instalação com:

```powershell
wsl --version
docker --version
docker compose version
```

Caso o WSL não esteja instalado ou atualizado, execute o PowerShell como administrador e use:

```powershell
wsl --install
wsl --update
```

Depois, abra o Docker Desktop e aguarde até o mecanismo Docker estar em execução.

#### macOS e Linux

Instale o Docker Desktop compatível com o seu sistema e confirme que o Docker está iniciado. Verifique no terminal:

```bash
docker --version
docker compose version
```

> **Importante:** o projeto utiliza containers Linux. No Windows, mantenha o Docker Desktop configurado para usar WSL 2.

### 2. Baixar o projeto

```bash
git clone https://github.com/WebSec-Inspector/websec-inspector.git
cd websec-inspector
```

### 3. Preparar o segredo local e subir o ambiente

Copie o exemplo e gere uma chave aleatória para JWT. A chave fica no `.env`, ignorado pelo Git.

```bash
cp .env.example .env
python -c "from pathlib import Path; import secrets; p=Path('.env'); s=p.read_text(); p.write_text(s.replace('JWT_SECRET=', 'JWT_SECRET='+secrets.token_urlsafe(48), 1))"
```

O Compose falha se `JWT_SECRET` estiver vazio. Use uma chave diferente em cada ambiente e não reutilize a chave de desenvolvimento em staging ou produção.

```bash
docker compose up --build
```

Na primeira execução, o Docker irá baixar as imagens necessárias, construir `backend`, `frontend` e `worker`, criar as redes internas do projeto e iniciar PostgreSQL, Redis, OWASP ZAP, os proxies `scan-egress` e `backend-egress` e MailHog. O ZAP não tem saída direta; requisições de alvo passam pelo proxy do scanner, que restringe endereços e portas. A API usa outro proxy para verificar meta tags. A exceção de fixture local não é usada na composição de produção. Portas de desenvolvimento publicadas no host ficam limitadas a `127.0.0.1`, incluindo a API do ZAP.

Prometheus e Grafana são opcionais. Para incluir esses serviços locais, utilize
`docker compose --profile monitoring up -d`.

Após a primeira construção, para iniciar o ambiente novamente:

```bash
docker compose up
```

Para executar em segundo plano:

```bash
docker compose up -d
```

### 4. Acessar os serviços

| Serviço | Endereço |
|---|---|
| Websec Inspector | https://52-14-137-110.sslip.io/login |
| Frontend | http://localhost:5173 |
| Backend API (mesma origem) | http://localhost:5173/api |
| Swagger UI | http://localhost:5173/swagger-ui.html |
| MailHog | http://localhost:8025 |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 |
| OWASP ZAP | http://localhost:8090 |

### 5. Parar e reiniciar

Parar os containers:

```bash
docker compose down
```

Parar e remover também os volumes persistentes do projeto, apagando banco e relatórios locais:

```bash
docker compose down -v
```

Ver logs dos serviços:

```bash
docker compose logs -f
```

Ver o estado dos containers:

```bash
docker compose ps
```

## Funcionamento do ambiente

O `docker-compose.yml` inicia os serviços e liga suas dependências. O fluxo principal é:

```text
Frontend ──→ Backend API ──→ PostgreSQL (estado durável e jobs)
                    │
                    ├──────→ Redis (notificação)
                    └──────→ backend-egress (verificação por meta tag)

Worker (claim com lease) ──→ OWASP ZAP ──→ scan-egress ──→ alvo HTTP/HTTPS autorizado
       └──────────────────────────────→ Findings, PDF e e-mail
```

A aplicação frontend conversa com a API. A API grava o scan autorizado no PostgreSQL e usa Redis para notificar o worker. O worker reivindica o job no banco com lease e token de posse, executa o ZAP, persiste os resultados e processa PDF e e-mail em estados separados.

## Documentação

### Sessão e cookies

Login/cadastro mantêm a resposta `{token}` e emitem refresh rotativo em cookie
HttpOnly, SameSite=Strict, Path=/api/auth. Novos access JWT duram 15 minutos;
refresh expira sete dias após o login, mesmo com rotações. Logout/replay revogam
a família de refresh; access JWT já emitido permanece válido até seu `exp`.
Tokens antigos mantêm sua expiração original. Consulte [o contrato de sessão](docs/session.md).

Produção HTTPS usa `WEBSEC_REFRESH_COOKIE_SECURE=true` (padrão). Para HTTP local,
defina explicitamente `WEBSEC_REFRESH_COOKIE_SECURE=false` no ambiente do backend
ou no `.env` do Docker Compose. CORS com credenciais aceita origens explícitas
separadas por vírgula via `WEBSEC_CORS_ORIGINS` (padrão `http://localhost:5173`),
sem wildcard nem caminho. Mantenha frontend e API no mesmo site para o cookie
Strict; em produção o proxy usa `/api` na mesma origem. O cliente usa credenciais
nas chamadas e renova automaticamente uma vez ao receber 401.

Logout remove o acesso local imediatamente. Se a revogação remota falhar,
um aviso persistente oferece nova tentativa; login/cadastro aguardam revogar a
sessão anterior antes de enviar credenciais. A pendência sobrevive à recarga e
impede renovação automática. Alterações de identidade em outra aba também
invalidam requisições antigas antes de qualquer retry.

Após migração 013, não remova hashes consumidos de famílias ainda válidas: eles
detectam replay. Manutenção pode excluir famílias expiradas (`expires_at < now()`);
as linhas de refresh são removidas por cascade. Não registre cookies/tokens/hashes.

- [`docs/hospedagem.md`](docs/hospedagem.md) — hospedagem na AWS, acesso público, CI/CD e operação.
- [`docs/oracle-cloud.md`](docs/oracle-cloud.md) — alternativa de infraestrutura Oracle, pendente de capacidade A1.
- [`docs/arquitetura.md`](docs/arquitetura.md) — arquitetura, fluxo e decisões técnicas.
- [`docs/equipe.md`](docs/equipe.md) — designação técnica, organização das responsabilidades.
- [`docs/requisitos.md`](docs/requisitos.md) — requisitos funcionais, não funcionais e de segurança.

O backlog operacional, prioridades, responsáveis e andamento devem ser acompanhados no [GitHub Projects](https://github.com/orgs/WebSec-Inspector/projects/1).
