# TeleTracks — Rastreio de Entregas

Sistema próprio para acompanhamento de entregas de mercadorias via GPS dos celulares da empresa usando o app **Traccar Client**, sem depender do Traccar Server.

```text
Traccar Client -> API FastAPI (Render) -> Supabase (PostgreSQL + PostGIS) <- Painel Web (Netlify)
```

## Recursos

- **Mapa em tempo real:** posição, velocidade, bateria, tempo desde o último sinal, destaque visual para aparelhos sem sinal e lista lateral.
- **Detecção automática de visitas (geofence):** entrada, confirmação por tempo mínimo de permanência, saída com margem anti-oscilação e reprocessamento de lotes enviados após período sem internet.
- **Gestão de entregas e clientes:** cadastro de clientes clicando no mapa com visualização do raio de cerca, entregas do dia e linha do tempo (chegada, saída e duração).
- **Alertas operacionais:** chegada, saída, aparelho sem sinal e bateria baixa no painel e via Telegram (opcional).
- **Relatórios e LGPD:** histórico de trajeto por dia, exportação CSV de permanência por cliente/motorista e rotina automática de retenção de posições.

## Stack

| Camada | Tecnologia |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2 async, asyncpg |
| Banco e Auth | Supabase (PostgreSQL + PostGIS + Supabase Auth JWT) |
| Frontend | HTML, CSS e JavaScript puro (ES modules), Leaflet + OpenStreetMap |
| Deploy | API no Render (`render.yaml`), painel no Netlify (`netlify.toml`) |
| Testes | `pytest` |

## Estrutura do projeto

```text
teletracks/
├── render.yaml                # Blueprint da API no Render
├── netlify.toml               # Publicação do painel no Netlify
├── backend/
│   ├── requirements.txt
│   ├── .env.example
│   ├── app/
│   │   ├── main.py
│   │   ├── core/              # config, db, auth, logging
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── routers/           # ingest, motoristas, dispositivos, clientes,
│   │   │                      # entregas, mapa, visitas, alertas, relatorios
│   │   └── services/          # traccar_parser, geofence, deteccao,
│   │                          # verificador, notificacoes
│   └── tests/
├── frontend/
│   ├── index.html
│   ├── mapa.html
│   ├── entregas.html
│   ├── clientes.html
│   ├── motoristas.html
│   ├── relatorios.html
│   └── assets/{css,img,js}/
├── supabase/migrations/       # Migrations SQL (PostGIS + RLS)
└── tools/simulador.py         # Simulador de rotas no formato A do Traccar Client
```

## Executando localmente

### 1. Banco de dados (Supabase)

1. Crie um projeto no [Supabase](https://supabase.com/).
2. Aplique a migration [`supabase/migrations/0001_estrutura_inicial.sql`](supabase/migrations/0001_estrutura_inicial.sql) no SQL Editor do Supabase (ou via Supabase CLI).
3. Todas as tabelas já são criadas com **RLS ativado** e sem políticas públicas: o painel acessa os dados somente pela API.

### 2. Backend (FastAPI)

```bash
cd backend
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux/macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Edite `backend/.env` preenchendo suas credenciais reais (nunca envie `.env` para o Git):

- `DATABASE_URL`: string PostgreSQL do Supabase usando o driver `postgresql+asyncpg://...`
- `SUPABASE_URL` e `SUPABASE_ANON_KEY`: dados do projeto no Supabase
- `INGEST_TOKEN`: token longo e aleatório usado na URL do Traccar Client
- `CORS_ORIGINS`: origens permitidas (ex.: `http://localhost:5500,https://SEU-PAINEL.netlify.app`)
- `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`: opcionais, para envio de alertas no Telegram

Inicie a API:

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Verifique o health check em `http://127.0.0.1:8000/health`.

### 3. Frontend (Painel web)

O painel é 100% estático (sem build). Sirva a pasta `frontend/` localmente, por exemplo na porta `5500`:

```bash
python -m http.server 5500 --directory frontend
```

Acesse `http://localhost:5500` no navegador.

### 4. Testes e simulador de rotas

Execute a suíte de testes a partir da raiz do repositório:

```bash
pytest backend/tests
```

Para testar uma rota completa (aproximar -> permanecer parado -> sair) contra a API local:

```bash
python tools/simulador.py --url http://127.0.0.1:8000 --device-id 123456 --lat -6.76 --lon -38.23
```

Para simular perda de internet com reenvio em lote (offline buffering):

```bash
python tools/simulador.py --url http://127.0.0.1:8000 --device-id 123456 --lat -6.76 --lon -38.23 --sem-internet
```

## Deploy em produção

### 1. Supabase

- Confirme que todas as migrations em `supabase/migrations/` foram aplicadas.
- Cadastre os usuários no **Supabase Auth** e insira o papel (`admin` ou `operador`) correspondente na tabela `usuarios`.
- Verifique os limites do seu plano do Supabase (espaço em disco e pausa automática por inatividade em planos gratuitos).

### 2. API no Render (`render.yaml`)

1. No painel do [Render](https://render.com/), crie um **Blueprint** apontando para este repositório (o Render lerá automaticamente o arquivo [`render.yaml`](render.yaml)).
2. O Blueprint já configura:
   - Diretório raiz: `backend`
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health check: `/health`
   - **Plano que não hiberne** (`starter`) e **uma única instância** (`numInstances: 1`), obrigatório para o verificador periódico em memória.
3. Preencha no painel do Render todas as variáveis marcadas com `sync: false`:
   - `DATABASE_URL`
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `INGEST_TOKEN` (gere um valor longo e aleatório)
   - `CORS_ORIGINS` (inclua a URL final do Netlify, ex.: `https://seu-painel.netlify.app`)
   - `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` (se usar alertas no Telegram)
4. Após o deploy, confirme que `https://SUA-API.onrender.com/health` responde `200` com `"banco": "conectado"`.

### 3. Painel no Netlify (`netlify.toml`)

1. No painel do [Netlify](https://www.netlify.com/), conecte este repositório. O arquivo [`netlify.toml`](netlify.toml) já configura a publicação da pasta `frontend` e os cabeçalhos de segurança.
2. Para apontar o painel publicado para a API do Render sem gravar URLs fixas no Git, adicione um snippet em **Site configuration -> Build & deploy -> Post processing -> Snippet injection** (antes de `</head>`):
   ```html
   <script>
     window.API_URL = "https://SUA-API.onrender.com";
   </script>
   ```
   *(Como alternativa temporária para testes no navegador, você também pode definir `localStorage.setItem("rastreio_api_url", "https://SUA-API.onrender.com")` no console.)*
3. Atualize `CORS_ORIGINS` no Render com a URL final do site no Netlify.

## Configurando cada celular (Traccar Client)

1. Instale o aplicativo **Traccar Client** no celular da empresa.
2. Anote o identificador do aparelho e cadastre-o no painel (em **Motoristas**).
3. Configure a URL do servidor no app:
   ```text
   https://SUA-API.onrender.com/ingest/SEU_INGEST_TOKEN
   ```
4. Ajustes iniciais recomendados (calibre nos primeiros testes):
   - Precisão: **High**
   - Distância: **50 a 100 m**
   - Heartbeat parado: **300 s**
   - **Offline buffering:** ativado
5. Defina uma senha para proteger a tela de configurações do app.
6. Nas configurações do Android/iOS, permita localização **o tempo todo** e uso de bateria **sem restrições** (consulte [dontkillmyapp.com](https://dontkillmyapp.com/) para o modelo do aparelho).
7. Oriente o motorista a iniciar o rastreamento no começo da jornada e parar ao final.

## Validação antes do uso em toda a frota

- Teste durante cerca de uma semana com um celular real em rotas reais (inclusive passando por áreas sem sinal).
- Compare os horários de chegada, saída e duração no painel com os horários anotados pelo motorista e ajuste raio, tempo mínimo e distância se necessário.
- **Atenção ao raio padrão:** `RAIO_PADRAO_M=5000` (5 km) serve **apenas para testes iniciais**. Antes do uso real em produção, reduza `RAIO_PADRAO_M` para cerca de `150` m nas variáveis do Render e atualize o raio dos clientes já cadastrados.

## LGPD e boas práticas operacionais

- Recolha termo de ciência assinado por cada motorista explicando finalidade, horário de rastreamento e prazo de retenção dos dados.
- Rastreie apenas durante a jornada de trabalho.
- A rotina diária do verificador apaga automaticamente posições mais antigas que `RETENCAO_DIAS` (padrão: 90 dias).
- Mantenha `DEBUG=false` e `AUTH_DESABILITADA=false` em produção e restrinja o acesso ao painel apenas a quem precisa.
