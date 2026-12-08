-- Backend do Vinga: cada análise guardada com entrada, resultado e versões (dados, motor e API).
-- Rodar uma vez no SQL Editor do Supabase (é idempotente). Depende de perfis.sql (auth.users já existe).
--
-- Quem grava é a API (api/main.py), com a conexão do banco (DATABASE_URL), que ignora o RLS.
-- O RLS abaixo vale para o app falando direto com o Supabase: cada pessoa só enxerga o que é dela.
-- Os dados públicos agregados NÃO entram aqui: ficam em data/publicado/ (Parquet), lidos pela API.

create extension if not exists pgcrypto;   -- gen_random_uuid()

-- Edições mensais dos dados públicos (Receita, IBGE). Uma só fica ativa.
create table if not exists public.edicoes_dados (
  edicao          text primary key check (edicao ~ '^[0-9]{4}-[0-9]{2}$' or edicao = 'demo'),
  data_referencia date,
  publicada_em    timestamptz not null default now(),
  validacao       jsonb not null default '{}'::jsonb,   -- log-loss e erro fora da amostra (meta.json)
  ativa           boolean not null default false
);
create unique index if not exists edicoes_dados_uma_ativa on public.edicoes_dados (ativa) where ativa;

-- Versões do motor de decisão: pesos do Índice Vinga, tabelas e faixas. Calibrar = nova versão.
create table if not exists public.versoes_motor (
  versao      text primary key,
  parametros  jsonb not null,
  nota        text,                                      -- o que mudou e por quê
  criada_em   timestamptz not null default now(),
  ativa       boolean not null default false
);
create unique index if not exists versoes_motor_uma_ativa on public.versoes_motor (ativa) where ativa;

-- Catálogo de atividades (hoje em api/atividades.json; a API sincroniza ao subir).
create table if not exists public.atividades (
  id        text primary key,
  nome      text not null,
  cnaes     text[] not null,
  validado  boolean not null default false,              -- conferido na CONCLA?
  aviso     text,
  atualizada_em timestamptz not null default now()
);

-- Uma análise = o que a pessoa informou + com quais dados e regras foi calculada.
-- Sem nome, WhatsApp ou e-mail: isso fica em perfis/leads, com consentimento próprio.
create table if not exists public.analises (
  id               uuid primary key default gen_random_uuid(),
  usuario          uuid references auth.users (id) on delete set null,   -- nulo = anônima (só a sessão)
  sessao           text not null check (char_length(sessao) between 8 and 64),
  atividade_id     text,                                  -- ramo do app, ideia curada ou 'cnae-XXXXXXX'
  atividade_nome   text check (char_length(atividade_nome) <= 80),
  municipio_codigo text check (municipio_codigo ~ '^[0-9]{7}$'),
  bairro           text check (char_length(bairro) <= 80),
  entrada          jsonb not null,                        -- perfil financeiro, ideia, finanças, alavancas
  edicao           text references public.edicoes_dados (edicao),   -- nulo quando não houve dados de mercado
  versao_motor     text not null references public.versoes_motor (versao),
  versao_api       text not null,
  criada_em        timestamptz not null default now()
);
create index if not exists analises_usuario on public.analises (usuario, criada_em desc);
create index if not exists analises_sessao on public.analises (sessao, criada_em desc);
create index if not exists analises_mercado on public.analises (municipio_codigo, atividade_id);

-- O que foi mostrado, exatamente. Reabrir a análise devolve isto, mesmo que dados ou pesos mudem depois.
create table if not exists public.resultados (
  analise_id  uuid primary key references public.analises (id) on delete cascade,
  indice      smallint not null check (indice between 0 and 100),
  rotulo      text not null,
  parcial     boolean not null,
  motivo      text not null,
  acao        text not null,
  saida       jsonb not null,                             -- índice completo, plano e sinais do mercado
  latencia_ms int check (latencia_ms >= 0)
);

-- Explicação em linguagem simples (LLM). Só é mostrada se passou no verificador de números.
create table if not exists public.explicacoes (
  analise_id uuid primary key references public.analises (id) on delete cascade,
  modelo     text not null,
  texto      text not null,
  verificada boolean not null,
  criada_em  timestamptz not null default now()
);

-- Teste de vendas antes de investir: evidência de demanda real ligada à análise.
create table if not exists public.testes_venda (
  id           bigint generated always as identity primary key,
  analise_id   uuid not null references public.analises (id) on delete cascade,
  dias         int not null check (dias between 1 and 365),
  abordados    int not null check (abordados >= 0),
  interessados int not null check (interessados between 0 and abordados),
  compras      int not null check (compras between 0 and interessados),
  preco        numeric(10, 2) check (preco >= 0),
  criado_em    timestamptz not null default now()
);
create index if not exists testes_venda_analise on public.testes_venda (analise_id);

-- Aos 6, 12 e 24 meses: abriu? continua aberto? É o rótulo verdadeiro para calibrar o Índice.
create table if not exists public.acompanhamentos (
  id            bigint generated always as identity primary key,
  analise_id    uuid not null references public.analises (id) on delete cascade,
  usuario       uuid not null references auth.users (id) on delete cascade,
  meses         smallint not null check (meses in (6, 12, 24)),
  abriu         boolean not null,
  aberto_hoje   boolean,
  cnpj          char(14) check (cnpj ~ '^[0-9]{14}$'),    -- só com consentimento 'cnpj_acompanhamento'
  respondido_em timestamptz not null default now(),
  unique (analise_id, meses),
  check (abriu or aberto_hoje is distinct from true)    -- quem não abriu não pode estar aberto
);

-- LGPD: cada aceite com a versão do termo; revogar preenche revogado_em (nunca apaga o histórico).
create table if not exists public.consentimentos (
  id           bigint generated always as identity primary key,
  usuario      uuid not null references auth.users (id) on delete cascade,
  tipo         text not null check (tipo in ('termos', 'contato', 'marketing', 'cnpj_acompanhamento')),
  versao_termo text not null,
  aceito_em    timestamptz not null default now(),
  revogado_em  timestamptz
);
create index if not exists consentimentos_usuario on public.consentimentos (usuario, tipo);

-- ---------- RLS: o app só lê o que é da pessoa; quem grava é a API ----------
alter table public.edicoes_dados   enable row level security;
alter table public.versoes_motor   enable row level security;
alter table public.atividades      enable row level security;
alter table public.analises        enable row level security;
alter table public.resultados      enable row level security;
alter table public.explicacoes     enable row level security;
alter table public.testes_venda    enable row level security;
alter table public.acompanhamentos enable row level security;
alter table public.consentimentos  enable row level security;

grant select on public.atividades, public.edicoes_dados to anon, authenticated;
grant select on public.analises, public.resultados, public.explicacoes, public.testes_venda,
                public.acompanhamentos, public.consentimentos to authenticated;

drop policy if exists "atividades: todos leem" on public.atividades;
create policy "atividades: todos leem" on public.atividades for select using (true);
drop policy if exists "edicoes: todos leem" on public.edicoes_dados;
create policy "edicoes: todos leem" on public.edicoes_dados for select using (true);

drop policy if exists "analise: ler a propria" on public.analises;
create policy "analise: ler a propria" on public.analises for select using (auth.uid() = usuario);
drop policy if exists "resultado: ler o proprio" on public.resultados;
create policy "resultado: ler o proprio" on public.resultados for select
  using (exists (select 1 from public.analises a where a.id = analise_id and a.usuario = auth.uid()));
drop policy if exists "explicacao: ler a propria" on public.explicacoes;
create policy "explicacao: ler a propria" on public.explicacoes for select
  using (exists (select 1 from public.analises a where a.id = analise_id and a.usuario = auth.uid()));
drop policy if exists "teste de venda: ler o proprio" on public.testes_venda;
create policy "teste de venda: ler o proprio" on public.testes_venda for select
  using (exists (select 1 from public.analises a where a.id = analise_id and a.usuario = auth.uid()));
drop policy if exists "acompanhamento: ler o proprio" on public.acompanhamentos;
create policy "acompanhamento: ler o proprio" on public.acompanhamentos for select using (auth.uid() = usuario);
drop policy if exists "consentimento: ler o proprio" on public.consentimentos;
create policy "consentimento: ler o proprio" on public.consentimentos for select using (auth.uid() = usuario);
-- versoes_motor: sem política = só a API (conexão do banco) lê e grava.

-- Visão para calibrar o Índice: nota mostrada × o que aconteceu (só quem respondeu o acompanhamento).
create or replace view public.calibracao_indice as
select a.versao_motor, r.indice, r.rotulo, a.atividade_id, a.municipio_codigo,
       c.meses, c.abriu, c.aberto_hoje, a.criada_em as analisada_em, c.respondido_em
from public.analises a
join public.resultados r on r.analise_id = a.id
join public.acompanhamentos c on c.analise_id = a.id;
revoke all on public.calibracao_indice from anon, authenticated;
