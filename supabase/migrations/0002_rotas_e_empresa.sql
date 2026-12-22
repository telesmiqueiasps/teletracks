-- TeleTracks: endereço fixo da empresa, rotas planejadas nas entregas e alerta de desvio de rota.

create table if not exists empresa_config (
  id int primary key default 1 check (id = 1),
  nome text not null default 'Base da Empresa',
  endereco text,
  local geography(point, 4326) not null,
  atualizado_em timestamptz not null default now()
);

alter table empresa_config enable row level security;

alter table entregas
  add column if not exists origem_nome text,
  add column if not exists origem_local geography(point, 4326),
  add column if not exists rota_nome text,
  add column if not exists rota_distancia_m int check (rota_distancia_m is null or rota_distancia_m >= 0),
  add column if not exists rota_duracao_seg int check (rota_duracao_seg is null or rota_duracao_seg >= 0),
  add column if not exists rota_geom geometry(linestring, 4326),
  add column if not exists cor_rota text,
  add column if not exists tolerancia_desvio_m int not null default 300
    check (tolerancia_desvio_m between 50 and 5000),
  add column if not exists pontos_fora_rota int not null default 0,
  add column if not exists em_desvio_rota boolean not null default false;

alter table alertas drop constraint if exists alertas_tipo_check;
alter table alertas add constraint alertas_tipo_check
  check (tipo in ('chegada', 'saida', 'sem_sinal', 'bateria_baixa', 'desvio_rota'));
