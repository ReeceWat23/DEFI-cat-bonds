-- trigger_specs: the terms of API-based deals (DEAL 011/PLAN.md §3).
--
-- hash     sha256 of the canonical spec (ui/api/_spec.py). It is also what the
--          trigger contract stores in valuePath, so
--            triggers.value_path = trigger_specs.hash
--          links a deployed trigger to its exact terms.
-- status   draft -> approved | rejected, and final after that
--
-- Terms never change: editing a deal makes a new hash, so a new row. The
-- database enforces that, along with final decisions.

create table public.trigger_specs (
  hash           text primary key check (hash ~ '^[0-9a-f]{64}$'),
  spec           jsonb not null check (jsonb_typeof(spec) = 'object'),
  product_id     text not null,
  name           text not null check (length(trim(name)) > 0),
  notes          text not null default '',
  author         text not null default '',
  author_kind    text not null default 'person' check (author_kind in ('person', 'agent')),
  status         text not null default 'draft' check (status in ('draft', 'approved', 'rejected')),
  reviewer       text not null default '',
  reviewer_note  text not null default '',
  reviewed_at    timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

create index trigger_specs_status_idx on public.trigger_specs (status, created_at desc);

create trigger trigger_specs_set_updated_at
before update on public.trigger_specs
for each row execute function public.set_updated_at();

create or replace function public.trigger_specs_guard()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.hash is distinct from old.hash or new.spec is distinct from old.spec then
    raise exception 'saved terms cannot change; save a new spec instead';
  end if;
  if old.status <> 'draft' and new.status is distinct from old.status then
    raise exception 'this spec was already %', old.status;
  end if;
  return new;
end;
$$;

create trigger trigger_specs_guard
before update on public.trigger_specs
for each row execute function public.trigger_specs_guard();

-- Server-side only, like rpos and triggers: RLS on, no policies.
alter table public.trigger_specs enable row level security;
