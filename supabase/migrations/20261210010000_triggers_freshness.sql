-- triggers: status is now computed from the chain (ui/api/_triggers.py).
--
--   'pending'  no report posted yet          (replaces 'deploying')
--   'live'     latest report is younger than max_report_age
--   'stale'    latest report is too old to settle a bond
--   'retired'  set by hand; refreshes never change it
--
-- checked_at: the last time the API or the refresh sweep read the trigger from the chain.
--
-- The canonical slot is now held by any non-retired master, so a master that
-- goes stale still blocks a second one. Retire it to replace it.

alter table public.triggers drop constraint triggers_status_check;
update public.triggers set status = 'pending' where status = 'deploying';
alter table public.triggers add constraint triggers_status_check
  check (status in ('pending', 'live', 'stale', 'retired'));
alter table public.triggers alter column status set default 'pending';

alter table public.triggers add column checked_at timestamptz;

drop index public.triggers_one_live_master_idx;
create unique index triggers_one_master_idx on public.triggers (network, deal_type)
  where scope = 'master' and status <> 'retired';

-- ── rpos.trigger_id, filled by the database ─────────────────────────────────
-- Every bond row points at its trigger row, so analysis can join
--   select r.*, t.* from rpos r join triggers t on t.id = r.trigger_id
-- (or, through the API / PostgREST, select=*,trigger:triggers(*)) without
-- matching addresses by hand. The match is (network, trigger_address); EVM
-- addresses compare lowercase (triggers.address is stored lowercase),
-- Solana base58 is case-sensitive.

create or replace function public.trigger_address_key(address text)
returns text
language sql
immutable
set search_path = ''
as $$
  select case when address like '0x%' then lower(address) else address end
$$;

-- A bond written with a trigger_address (and no trigger_id) gets linked.
create or replace function public.rpos_fill_trigger_id()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.trigger_address is not null
     and (new.trigger_id is null
          or (tg_op = 'UPDATE' and new.trigger_address is distinct from old.trigger_address)) then
    select t.id into new.trigger_id
    from public.triggers t
    where t.network = new.network
      and t.address = public.trigger_address_key(new.trigger_address);
  end if;
  return new;
end;
$$;

create trigger rpos_fill_trigger_id
before insert or update of trigger_address, trigger_id, network on public.rpos
for each row execute function public.rpos_fill_trigger_id();

-- A trigger saved after its bonds were written links them retroactively.
create or replace function public.triggers_link_bonds()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  update public.rpos r
  set trigger_id = new.id
  where r.trigger_id is null
    and r.network = new.network
    and public.trigger_address_key(r.trigger_address) = new.address;
  return new;
end;
$$;

create trigger triggers_link_bonds
after insert on public.triggers
for each row execute function public.triggers_link_bonds();

-- Backfill rows written before this migration.
update public.rpos r
set trigger_id = t.id
from public.triggers t
where r.trigger_id is null
  and r.trigger_address is not null
  and t.network = r.network
  and t.address = public.trigger_address_key(r.trigger_address);
