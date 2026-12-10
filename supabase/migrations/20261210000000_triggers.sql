-- triggers: every deployed trigger contract, any chain (plans/launch-readiness §2).
--
-- First slice of the products / deal_types / triggers plan: just the triggers
-- table and a link from rpos. Rows are written only by the bond API
-- (POST /api/triggers), which reads the trigger from the chain first, so the
-- product snapshot and reporter here are the chain's, not the browser's.
--
-- network      CAIP-2 id, same convention as rpos.network (20261121000000_rpos_network.sql)
-- environment  'local' | 'testnet' | 'mainnet'
-- deal_type    what it serves in Build a Bond: 'economic' | 'industry' today
--              (NOAA etc. later; free text until deal_types exists)
-- scope        'master': canonical, shared by every public bond of its deal type
--              'deal':   deployed for one bond (Admin / structured deals)
-- status       'live' once registered; 'stale' / 'retired' are set by the monitor or by hand
-- last_report_* the newest on-chain report seen at register/refresh time
--
-- Statuses, the master index and checked_at were revised in
-- 20261210010000_triggers_freshness.sql.

create table public.triggers (
  id               bigint generated always as identity primary key,
  network          text not null,
  environment      text not null check (environment in ('local', 'testnet', 'mainnet')),
  address          text not null,
  deal_type        text,
  scope            text not null default 'deal' check (scope in ('master', 'deal')),
  status           text not null default 'live' check (status in ('deploying', 'live', 'stale', 'retired')),
  product_id       text not null,
  product_version  integer not null,
  value_path       text not null,
  units            text,
  max_report_age   bigint not null check (max_report_age > 0),   -- seconds
  endpoint_hash    text,                                          -- keccak256(endpoint URL), 0x hex
  owner            text not null,
  reporter         text not null,
  report_count     bigint not null default 0,
  last_report_at   timestamptz,
  last_value       numeric,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint triggers_network_address_key unique (network, address)
);

create index triggers_lookup_idx on public.triggers (network, deal_type, scope, status);
create index triggers_environment_idx on public.triggers (environment);

-- One live master trigger per (network, deal_type): that is the "canonical" one
-- Build a Bond posts against. Retire the old one before registering a new one.
create unique index triggers_one_live_master_idx on public.triggers (network, deal_type)
  where scope = 'master' and status = 'live';

create trigger triggers_set_updated_at
before update on public.triggers
for each row execute function public.set_updated_at();

-- Server-side only, like rpos: RLS on, no policies, so only the service-role key
-- (the bond API) can read or write.
alter table public.triggers enable row level security;

-- Bonds point at their trigger row. Nullable: rows from before this migration,
-- and bonds whose trigger was never registered, keep only trigger_address.
alter table public.rpos add column trigger_id bigint references public.triggers (id) on delete set null;
create index rpos_trigger_id_idx on public.rpos (trigger_id);
