-- Migration inicial: estrutura do banco de dados do Rastreio de Entregas.
-- Todos os horários são armazenados em timestamptz (UTC).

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

-- Ativa RLS em todas as tabelas sem políticas para anon/authenticated:
-- o painel acessa os dados somente pela API.
alter table usuarios enable row level security;
alter table motoristas enable row level security;
alter table dispositivos enable row level security;
alter table clientes enable row level security;
alter table entregas enable row level security;
alter table posicoes enable row level security;
alter table visitas enable row level security;
alter table alertas enable row level security;
