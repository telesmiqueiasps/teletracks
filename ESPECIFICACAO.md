# Rastreio de Entregas: especificação para desenvolvimento

> Documento para um assistente de IA na IDE. Leia tudo antes de gerar código e siga as fases da seção 13.

## 1. Objetivo

Acompanhar entregas de mercadorias pelo GPS dos celulares da empresa:

- ver no mapa onde cada motorista está;
- avisar quando chegar a um endereço de entrega;
- medir quanto tempo ficou no local;
- avisar quando sair;
- consultar o histórico e os relatórios.

O app no celular é o **Traccar Client** (pronto). **Não** será usado o Traccar Server: a API e o painel são próprios.

```
Traccar Client -> API FastAPI -> Supabase (PostgreSQL + PostGIS) <- Painel web
```

## 2. Stack

| Camada | Tecnologia |
|---|---|
| Backend | Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2 async, asyncpg |
| Banco | Supabase (PostgreSQL + PostGIS) |
| Login | Supabase Auth; a API valida o JWT |
| Frontend | HTML, CSS e JavaScript puro (ES modules), sem build |
| Mapa | Leaflet + OpenStreetMap |
| Deploy | API no Render, painel no Netlify |
| Testes | pytest |

## 3. Estrutura do monorepo

```
rastreio-entregas/
├── AGENTS.md                  # regras para a IA (seção 15)
├── README.md
├── .gitignore
├── render.yaml
├── netlify.toml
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
│   │   └── services/
│   │       ├── traccar_parser.py
│   │       ├── geofence.py    # máquina de estados (função pura)
│   │       ├── verificador.py # tarefa periódica
│   │       └── notificacoes.py
│   └── tests/
├── frontend/
│   ├── index.html             # login
│   ├── mapa.html
│   ├── entregas.html
│   ├── clientes.html
│   ├── motoristas.html
│   ├── relatorios.html
│   └── assets/{css,js}/
├── supabase/migrations/
└── tools/simulador.py         # envia rotas falsas para testar
```

## 4. Variáveis de ambiente (backend/.env.example)

```
DATABASE_URL=postgresql+asyncpg://usuario:senha@host:5432/postgres
SUPABASE_URL=https://SEU-PROJETO.supabase.co
SUPABASE_ANON_KEY=
INGEST_TOKEN=gere-um-valor-longo-e-aleatorio
CORS_ORIGINS=http://localhost:5500,https://SEU-PAINEL.netlify.app
TIMEZONE=America/Fortaleza
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
RAIO_PADRAO_M=5000
MIN_PERMANENCIA_SEG=180
MARGEM_SAIDA_M=50
PRECISAO_MAXIMA_M=100
RETENCAO_DIAS=90
```

Nenhum segredo vai para o Git nem para o frontend.

## 5. Banco de dados

Criar como migration. Horários em `timestamptz` (UTC).

```sql
create extension if not exists postgis;

create table usuarios (
  id uuid primary key references auth.users(id) on delete cascade,
  nome text not null,
  papel text not null check (papel in ('admin','operador'))
);

create table motoristas (
  id uuid primary key default gen_random_uuid(),
  nome text not null,
  telefone text,
  ativo boolean not null default true
);

create table dispositivos (
  id uuid primary key default gen_random_uuid(),
  identificador text not null unique,   -- o mesmo do Traccar Client
  motorista_id uuid references motoristas(id),
  ultima_posicao geography(point,4326),
  ultimo_fix timestamptz,
  ultimo_recebimento timestamptz,
  bateria int
);

create table clientes (
  id uuid primary key default gen_random_uuid(),
  nome text not null,
  endereco text,
  local geography(point,4326) not null,
  raio_m int not null default 5000 check (raio_m between 30 and 10000),
  ativo boolean not null default true
);

create table entregas (
  id uuid primary key default gen_random_uuid(),
  cliente_id uuid not null references clientes(id),
  motorista_id uuid not null references motoristas(id),
  data date not null,
  nota text,
  ordem int,
  status text not null default 'pendente'
    check (status in ('pendente','no_local','concluida','cancelada'))
);

create table posicoes (
  id bigint generated always as identity primary key,
  dispositivo_id uuid not null references dispositivos(id),
  fix_time timestamptz not null,
  recebido_em timestamptz not null default now(),
  local geography(point,4326) not null,
  precisao_m real,
  velocidade_kmh real,
  direcao real,
  bateria int,
  unique (dispositivo_id, fix_time)     -- reenvio não duplica
);

create table visitas (
  id uuid primary key default gen_random_uuid(),
  dispositivo_id uuid not null references dispositivos(id),
  motorista_id uuid references motoristas(id),
  cliente_id uuid not null references clientes(id),
  entrega_id uuid references entregas(id),
  estado text not null check (estado in ('candidata','confirmada','encerrada')),
  chegada timestamptz not null,
  saida timestamptz,
  pontos_fora int not null default 0,
  primeiro_fora timestamptz,
  duracao_seg int generated always as
    (extract(epoch from (saida - chegada))::int) stored
);

create unique index uma_visita_aberta
  on visitas (dispositivo_id, cliente_id) where saida is null;

create table alertas (
  id bigint generated always as identity primary key,
  tipo text not null check (tipo in ('chegada','saida','sem_sinal','bateria_baixa')),
  dispositivo_id uuid references dispositivos(id),
  visita_id uuid references visitas(id),
  mensagem text not null,
  ocorrido_em timestamptz not null,
  criado_em timestamptz not null default now(),
  lido boolean not null default false,
  unique (tipo, visita_id)
);

create index on posicoes (dispositivo_id, fix_time desc);
create index on clientes using gist (local);
create index on visitas (cliente_id, chegada desc);
```

Ativar **RLS em todas as tabelas**, sem políticas para `anon` e `authenticated`: o painel acessa os dados somente pela API.

## 6. Recebimento de posições

Rota: `POST /ingest/{INGEST_TOKEN}` (aceitar também `GET`).

### Formatos

O parser deve aceitar os dois.

**A) Parâmetros na URL ou `application/x-www-form-urlencoded`**

| Campo | Significado |
|---|---|
| `id` ou `deviceid` | identificador do aparelho |
| `lat`, `lon` | coordenadas |
| `timestamp` | Unix (s ou ms) ou ISO 8601 |
| `speed` | em **nós** (km/h = valor x 1,852) |
| `bearing` ou `heading` | direção |
| `accuracy` | precisão em metros |
| `batt` | bateria em % |

**B) JSON (versões antigas do app)**

```json
{
  "device_id": "123456",
  "location": {
    "timestamp": "2026-12-21T12:00:00Z",
    "coords": {"latitude": -6.76, "longitude": -38.23, "speed": 3.2,
               "heading": 90, "accuracy": 12},
    "battery": {"level": 0.82}
  }
}
```

Aqui `speed` é em **m/s** e a bateria vai de 0 a 1. `location` pode ser uma lista.

### Regras

1. Responder `200` somente depois de gravar. Erro de banco responde `5xx`, para o app reenviar.
2. Aparelho desconhecido ou dado inválido: registrar no log e responder `200`, para não travar a fila do app.
3. Token errado: `401`.
4. Posição repetida: ignorar (`on conflict do nothing`).
5. Guardar posições imprecisas, mas **não usá-las** na detecção.
6. `ultima_posicao` só muda se o `fix_time` for mais novo.
7. Não escrever o token nos logs (mascarar também o log de acesso do Uvicorn, que mostra a URL).
8. Logar o corpo bruto quando `DEBUG=true`, para conferir o formato real do aparelho.

## 7. Detecção de chegada e saída

`geofence.py` deve ser uma função pura: recebe o estado e uma posição, devolve o novo estado e os eventos.

- **Entrada:** posição dentro de `raio_m` cria visita `candidata`; `chegada` = `fix_time` desse ponto.
- **Confirmação:** continua dentro por `MIN_PERMANENCIA_SEG` -> `confirmada`, gera alerta de chegada e entrega vira `no_local`.
- **Passagem:** saiu antes do tempo mínimo -> apagar a candidata.
- **Saída:** 2 posições seguidas além de `raio_m + MARGEM_SAIDA_M` -> `encerrada`; `saida` = `fix_time` do primeiro ponto fora. Gera alerta e entrega vira `concluida`.
- **Volta:** um ponto dentro zera a contagem de pontos fora.
- **Sem pontos por muito tempo:** se o ponto seguinte já estiver fora e o intervalo desde a chegada superar o mínimo, confirmar e encerrar, marcando o horário como aproximado nos logs.

**Importante:** parado, o app envia menos posições. O `verificador.py` roda a cada 1 minuto e confirma candidatas antigas cuja última posição ainda está dentro do raio.

**Pontos atrasados:** processar em ordem de `fix_time`. Se chegar um ponto mais antigo que o último processado, recalcular as visitas do aparelho a partir daquele horário, sem repetir alertas.

Associação com a entrega: mesma motorista, mesmo cliente, data local do dia e status `pendente`. Sem entrega, a visita é registrada mesmo assim.

## 8. Outros alertas

- **Sem sinal:** sem receber nada há 15 minutos, em dia com entrega pendente.
- **Bateria baixa:** menor que 15%.
- Não repetir o mesmo alerta enquanto a condição continuar.
- Canais: painel e, se configurado, Telegram. Falha no Telegram não pode derrubar o recebimento de posições.

## 9. API do painel

Todas exigem JWT do Supabase. Cadastro e exclusão: só `admin`.

| Rota | Função |
|---|---|
| `GET/POST/PATCH /motoristas` | motoristas |
| `GET/POST/PATCH /dispositivos` | aparelhos e vínculo com motorista |
| `GET/POST/PATCH /clientes` | clientes, local e raio |
| `GET/POST/PATCH /entregas` | entregas do dia |
| `GET /mapa/atual` | última posição de cada aparelho |
| `GET /dispositivos/{id}/trajeto?data=` | caminho do dia |
| `GET /visitas?inicio=&fim=` | visitas e durações |
| `GET /alertas` e `PATCH /alertas/{id}` | alertas |
| `GET /relatorios/permanencia.csv` | tempo por cliente e motorista |
| `GET /health` | verificação |

## 10. Painel

- **Login** com Supabase Auth.
- **Mapa:** marcadores com nome, velocidade, bateria e "última posição há X min"; cinza quando sem sinal; lista lateral; alertas com aviso sonoro opcional; atualização a cada 15 s.
- **Entregas:** cadastro do dia, status e linha do tempo (chegada, saída, duração).
- **Clientes:** marcar o local clicando no mapa e ajustar o raio vendo o círculo. O raio começa em `RAIO_PADRAO_M` (5 km, valor de teste) e pode ser alterado por cliente.
- **Motoristas:** cadastro e identificador do aparelho.
- **Relatórios:** filtro por período, motorista e cliente; exportar CSV.
- Funcionar em celular e computador. Exibir horários no fuso configurado. Escapar todo texto vindo do banco.

## 11. LGPD

- Termo de ciência assinado por cada motorista, explicando finalidade, horário e prazo de guarda.
- Rastrear só durante a jornada.
- Apagar posições mais antigas que `RETENCAO_DIAS` (rotina diária).
- Acesso ao painel restrito a quem precisa.

## 12. Testes obrigatórios

Parser (dois formatos e unidades); passagem rápida não gera alerta; chegada confirmada; GPS oscilando na borda; saída; parado sem novos pontos; lote atrasado; posição repetida; precisão ruim; token errado.

`tools/simulador.py` deve enviar uma rota falsa (aproximar, parar, sair) no formato A, com opção de simular falta de internet.

## 13. Fases

Terminar, testar e fazer commit de cada fase antes da próxima.

1. **Base:** estrutura, config, conexão, migration, `/health`.
2. **Recebimento:** parser, `/ingest`, simulador, testes.
3. **Mapa:** login, `/mapa/atual`, `mapa.html`.
4. **Detecção:** clientes, `geofence.py`, verificador, visitas.
5. **Operação:** entregas, alertas, Telegram.
6. **Relatórios:** CSV, trajeto, retenção.
7. **Deploy:** `render.yaml`, `netlify.toml`, README.

**Pronto quando:** um celular real visita um endereço cadastrado e o painel mostra chegada, saída e duração corretas, inclusive após ficar sem internet.

## 14. Instruções para você

### Preparação
1. Crie o repositório vazio e um projeto no Supabase.
2. Salve este arquivo na raiz como `ESPECIFICACAO.md`.
3. Peça à IA: *"Leia ESPECIFICACAO.md inteiro. Crie o AGENTS.md da seção 15 e execute somente a fase 1. Depois pare, explique como testar e aguarde."*
4. Avance uma fase por vez.

### Deploy
- **Render:** raiz `backend`, build `pip install -r requirements.txt`, start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Use plano que **não hiberne** e **uma única instância**, por causa do verificador.
- **Netlify:** publique a pasta `frontend`.
- Confira os limites do seu plano do Supabase (espaço e pausa por inatividade).

### Configurar cada celular
1. Instale o **Traccar Client**.
2. Anote o identificador e cadastre no painel.
3. URL do servidor: `https://SUA-API.onrender.com/ingest/SEU_TOKEN`
4. Ajustes iniciais (calibre no teste): precisão **High**, distância **50 a 100 m**, heartbeat parado **300 s**, **offline buffering ligado**.
5. Defina uma senha para a tela de configurações.
6. Permita localização **o tempo todo** e uso de bateria **sem restrições** (veja dontkillmyapp.com para o modelo).
7. Inicie o rastreamento no começo da jornada e pare no fim.

### Antes de instalar em todos
Teste uma semana com um celular em rotas reais. Compare os horários do painel com os anotados pelo motorista e ajuste raio, tempo mínimo e distância.

**Atenção ao raio:** os 5 km servem só para testar. Antes do uso real, reduza `RAIO_PADRAO_M` para cerca de 150 m e atualize os clientes já cadastrados, que mantêm o raio antigo.

## 15. Conteúdo do AGENTS.md

```
- Siga ESPECIFICACAO.md. Se algo estiver ambíguo, pergunte.
- Trabalhe uma fase por vez e não antecipe as próximas.
- Código com nomes claros, textos e comentários em português.
- Nunca grave segredos no repositório.
- Mudanças no banco só por nova migration.
- Valide toda entrada; use consultas parametrizadas.
- Rode os testes antes de dizer que a fase terminou.
- Não invente o formato enviado pelo Traccar Client: confira no log real.
```