-- Durable worker liveness for controlled-MVP readiness.
-- The worker can only report its own runtime state; browser roles cannot access it.
create table if not exists aether_internal.aether_v2_worker_heartbeats (
  worker_id varchar(128) primary key,
  last_seen_at timestamptz not null,
  last_success_at timestamptz,
  last_error text,
  processed_count integer not null default 0
);
create index if not exists idx_aether_worker_heartbeats_last_seen
  on aether_internal.aether_v2_worker_heartbeats(last_seen_at);
alter table aether_internal.aether_v2_worker_heartbeats enable row level security;
revoke all on table aether_internal.aether_v2_worker_heartbeats from public, anon, authenticated;
grant select, insert, update on table aether_internal.aether_v2_worker_heartbeats to aether_runtime;
drop policy if exists aether_runtime_full_access on aether_internal.aether_v2_worker_heartbeats;
create policy aether_runtime_full_access
  on aether_internal.aether_v2_worker_heartbeats
  for all to aether_runtime
  using (true)
  with check (true);
