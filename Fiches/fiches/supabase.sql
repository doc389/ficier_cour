create table if not exists public.courses (
  id text primary key,
  title text not null,
  matiere text not null default '',
  texte text not null,
  pages jsonb not null,
  page_count int not null,
  resume_html text,
  formules_html text,
  created_at timestamptz not null default now()
);
alter table public.courses enable row level security;  -- aucun accès public
grant usage on schema public to service_role;
grant select, insert, update, delete on public.courses to service_role;
insert into storage.buckets (id, name, public)
values ('cours-pdfs', 'cours-pdfs', false) on conflict (id) do nothing;
