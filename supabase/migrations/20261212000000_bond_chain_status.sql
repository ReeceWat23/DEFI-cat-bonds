-- rpos: the bond's real lifecycle state, read from the contract.
--
-- Until now nothing wrote status_triggered after a bond was created, so a bond
-- that matured or triggered on-chain still said 0 ("ok") here.
--
-- chain_status         the contract's own status: funding | subscription | active | matured | triggered
--                      (CatBond.Status). Null until the first read.
-- status_triggered     kept in step with it for existing queries: 1 = triggered, 2 = matured, else 0
-- status_checked_at    when we last read it from the chain
-- status_changed_at    when we first saw the current chain_status
--
-- Filled by ui/api/_bonds.py (refresh_status / refresh_all): from Admin after a
-- bond action, and by the monitor's sweep. matured and triggered are final, so
-- the sweep stops re-reading a bond once it gets there.

alter table public.rpos add column chain_status text
  check (chain_status in ('funding', 'subscription', 'active', 'matured', 'triggered'));
alter table public.rpos add column status_checked_at timestamptz;
alter table public.rpos add column status_changed_at timestamptz;

create index rpos_chain_status_idx on public.rpos (chain_status);
