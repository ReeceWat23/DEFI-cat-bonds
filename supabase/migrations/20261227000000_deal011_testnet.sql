-- DEAL 011 on a real network (DEAL 011/PLAN.md phase 6).
--
-- 1. rpos.chain_status gains 'in_review': a DEAL 011 bond whose trigger crossed
--    and is inside its review window (CatBond.Status.InReview = 5).
-- 2. deal_evidence: the evidence file behind every report a DEAL 011 trigger
--    gets. The trigger stores the file's SHA-256 as monitorRef; the bond page
--    fetches the file by that hash. `body` is the exact canonical JSON text that
--    was hashed (sorted keys, no whitespace, UTF-8), so a round trip can never
--    change the hash. The API re-checks it before serving anything.
--    The reporter writes the row before it posts the report, so every posted
--    monitorRef has its file. Rows are never changed or deleted.

alter table public.rpos drop constraint if exists rpos_chain_status_check;
alter table public.rpos add constraint rpos_chain_status_check
  check (chain_status in ('funding', 'subscription', 'active', 'matured', 'triggered', 'in_review'));

create table public.deal_evidence (
  monitor_ref      text primary key check (monitor_ref ~ '^[0-9a-f]{64}$'),
  body             text not null,
  network          text not null,
  trigger_address  text not null,
  deal_id          text not null default '',
  spec_hash        text not null check (spec_hash ~ '^[0-9a-f]{64}$'),
  value            numeric not null,
  created_at       timestamptz not null default now()
);

create index deal_evidence_trigger_idx on public.deal_evidence (network, trigger_address, created_at desc);

create or replace function public.deal_evidence_guard()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  raise exception 'evidence files never change';
end;
$$;

create trigger deal_evidence_guard
before update or delete on public.deal_evidence
for each row execute function public.deal_evidence_guard();

-- Server-side only, like rpos, triggers and trigger_specs: RLS on, no policies.
alter table public.deal_evidence enable row level security;
