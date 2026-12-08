# MCP OpenBot — Meta Ads & Instagram (v0.1.1)

Servidor **Model Context Protocol (MCP)** em Python com **dois servidores MCP isolados** na mesma aplicação ASGI, acompanhado de um **painel administrativo React** para gestão multi-BM em tempo real com PostgreSQL:

- **`/mcp` (`meta-ads-mcp`):** **20 tools** para gestão completa de anúncios na Meta Marketing API (leitura, Biblioteca de Anúncios `search_ad_library`, insights com CPC/CPA/CPL/ROAS, CBO/ABO, `bid_amount`, posicionamentos manuais, vídeos e Experiments A/B oficiais).
- **`/mcp-instagram` (`instagram-mcp`):** **17 tools** para gestão completa do Instagram via Instagram Graph API (publicação de imagem, carrossel, Reel, Trial Reel `publish_instagram_trial_reel` e Story, listagem de mídias/Stories, ranking Top N, busca de comentários por termo, insights e moderação).
- **`/` (Painel React):** autenticação Super Admin (Argon2id + JWT), CRUD de Business Managers com criptografia Fernet no PostgreSQL, troca de BM ativa em tempo real sem reiniciar o Docker, busca/filtros no banco e paginação real.

---

## Segurança e Escala

- **Autenticação Bearer** em `/mcp`, `/mcp-instagram`, `/sse` e `/messages` (`MCP_API_TOKEN`) com comparação em tempo constante (`hmac.compare_digest`).
- **Autenticação JWT + Argon2id** nas rotas administrativas `/api/*`.
- **Rate Limit por IP (janela deslizante):**
  - `POST /api/auth/login`: 5 tentativas falhas / 15 min (HTTP `429`).
  - `/mcp` e `/mcp-instagram`: 120 req/min + bloqueio de força bruta após 10 tokens inválidos / 15 min (HTTP `429`).
  - Demais rotas `/api/*`: 60 req/min (HTTP `429`).
- **Paginação real:** offset/página com teto `100` em `GET /api/bms` (com índices PostgreSQL criados automaticamente no startup) e paginação por cursor (`limit` até `100` + `cursor`/`next_cursor`/`has_more`) nas tools MCP.
- **Proteção Anti-SSRF:** bloqueio de URLs locais/privadas (`localhost`, `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.169.254`) em uploads e publicações por URL.

---

## Estrutura do Projeto

```text
.
├── backend/
│   ├── src/meta_ads_mcp/
│   │   ├── server.py               # App ASGI (/mcp, /mcp-instagram, /api/*, SPA e middlewares)
│   │   ├── admin_api.py            # Rotas REST administrativas (/api/auth/*, /api/bms, /api/settings/*)
│   │   ├── db.py                   # Pool PostgreSQL, auto-migração de tabelas/índices e repositório
│   │   ├── security.py             # Argon2id, JWT, Fernet, rate limiters
│   │   ├── config.py               # Carregamento de variáveis de ambiente
│   │   ├── meta_http.py            # Helpers HTTP, validações, paginação por cursor e anti-SSRF
│   │   ├── meta_client.py          # Leitura e insights da Meta Marketing API
│   │   ├── meta_write_client.py    # Escrita Meta Ads (CBO, posicionamentos, vídeos, Ad Studies)
│   │   ├── service.py              # Camada de serviço Meta Ads (API real + modo mock)
│   │   ├── mcp_tools.py            # Registro das 20 tools MCP de Meta Ads
│   │   ├── instagram_client/       # Cliente Instagram Graph API modularizado (17 operações)
│   │   ├── instagram_constants.py  # Whitelists e helpers da Instagram Graph API
│   │   ├── instagram_service.py    # Camada de serviço do Instagram
│   │   └── instagram_mcp_tools.py  # Registro das 17 tools MCP de Instagram
│   ├── tests/                      # Suíte Pytest (77 testes unitários)
│   ├── .env.example
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/                       # Painel administrativo React + TypeScript + Vite + Vitest
├── docker/                         # Dockerfiles, docker-compose.local.yml, docker-compose.prod.yml
├── scripts/                        # Esteira pré-push (segredos, .env, limites, schema, auditorias e release)
├── .gitignore
└── README.md
```

---

## Tools MCP Disponíveis

### 1. MCP de Anúncios (`/mcp` — 20 tools)
- **Leitura & Descoberta (com cursor):** `list_ad_accounts`, `list_pages`, `list_ad_videos`, `list_businesses`, `list_ab_tests`, `search_ad_library`, `list_campaigns`, `list_adsets`, `list_ads`
- **Métricas:** `get_campaign_insights`, `get_insights` (CPC, CPA, CPL, CTR, ROAS)
- **Criação & Gestão (criados `PAUSED` por padrão):** `create_campaign` (CBO/ABO + `bid_strategy`), `create_adset` (`bid_amount_brl` + posicionamentos manuais), `upload_ad_image`, `upload_ad_video`, `create_ad_creative` (imagem ou `video_id` + thumbnail), `create_ad`, `update_status`, `update_budget`, `create_ab_test` (Ad Studies / Split Test oficial)

### 2. MCP de Instagram (`/mcp-instagram` — 17 tools)
- **Conta & Perfil:** `list_instagram_accounts`, `get_instagram_profile`, `get_publishing_limit`
- **Listagem, Ranking & Busca:** `list_instagram_media`, `list_instagram_stories`, `rank_instagram_media` (Top N por `likes`, `comments`, `shares`, `saved`, `reach`, `views`), `search_instagram_comments` (por termo nos últimos N posts ou em um `media_id`)
- **Publicação (2 etapas automáticas):** `publish_instagram_image`, `publish_instagram_reel`, `publish_instagram_trial_reel`, `publish_instagram_carousel`, `publish_instagram_story`
- **Métricas & Comentários:** `get_media_insights`, `get_account_insights`, `list_media_comments`, `reply_instagram_comment`, `moderate_instagram_comment` (`hide`, `unhide`, `delete`)

### Permissões recomendadas no Token da BM (System User)
- **Meta Ads & A/B:** `ads_read`, `ads_management`, `business_management`
- **Instagram:** `instagram_basic`, `instagram_content_publish`, `instagram_manage_insights`, `instagram_manage_comments`
- **Compartilhadas:** `pages_show_list`, `pages_read_engagement`

---

## Execução Local

### Docker Compose (recomendado)

```bash
docker compose -f docker/docker-compose.local.yml up -d --build
```

- **Painel React:** `http://localhost:5173`
- **Backend / Healthcheck:** `http://localhost:8000/health`
- **MCP Meta Ads:** `http://localhost:8000/mcp`
- **MCP Instagram:** `http://localhost:8000/mcp-instagram`

### Desenvolvimento sem Docker

**Backend:**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -e .
cp .env.example .env
.\.venv\Scripts\python.exe -m meta_ads_mcp.server --transport streamable-http --host 127.0.0.1 --port 8000
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev
```

---

## Deploy em Produção (Docker Swarm + Traefik)

1. Ajuste [docker/docker-compose.prod.yml](docker/docker-compose.prod.yml) definindo a `image`, o subdomínio (`mcp-meta-ads.seudominio.com`) e as variáveis sensíveis (`MCP_API_TOKEN`, `DATABASE_URL`, `SUPER_ADMIN_PASSWORD`, `JWT_SECRET`, `MCP_ENCRYPTION_KEY`).
2. Faça o build e publique a imagem a partir da raiz do projeto:

```bash
docker build -f docker/Dockerfile -t seu-usuario/mcp-meta-ads:latest .
docker push seu-usuario/mcp-meta-ads:latest
```

3. Faça o deploy na VPS:

```bash
docker stack deploy -c docker/docker-compose.prod.yml meta-ads-mcp
```

4. Endpoints em produção (mesmo domínio no Traefik, sem necessidade de nova rota):
   - **Healthcheck:** `curl https://mcp-meta-ads.seudominio.com/health`
   - **URL MCP Meta Ads:** `https://mcp-meta-ads.seudominio.com/mcp` (header `Authorization: Bearer <MCP_API_TOKEN>`)
   - **URL MCP Instagram:** `https://mcp-meta-ads.seudominio.com/mcp-instagram` (header `Authorization: Bearer <MCP_API_TOKEN>`)
   - **Painel Admin:** `https://mcp-meta-ads.seudominio.com/`

---

## Testes Unitários

**Backend (Pytest):**
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

**Frontend (Vitest + Build):**
```bash
cd frontend
npm test -- --run
npm run build
```
