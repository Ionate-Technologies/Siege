BEGIN;
SELECT 'CREATE ROLE siege_web LOGIN' WHERE NOT EXISTS (
    SELECT FROM pg_roles WHERE rolname = 'siege_web'
) \gexec
SELECT 'CREATE ROLE siege_api LOGIN' WHERE NOT EXISTS (
    SELECT FROM pg_roles WHERE rolname = 'siege_api'
) \gexec
SELECT 'CREATE ROLE siege_backup LOGIN' WHERE NOT EXISTS (
    SELECT FROM pg_roles WHERE rolname = 'siege_backup'
) \gexec
ALTER ROLE siege_web PASSWORD :'web_password';
ALTER ROLE siege_api PASSWORD :'api_password';
COMMIT;

SELECT 'CREATE DATABASE siege' WHERE NOT EXISTS (
    SELECT FROM pg_database WHERE datname = 'siege'
) \gexec
\connect siege
BEGIN;
REVOKE ALL ON DATABASE siege FROM PUBLIC;
GRANT CONNECT ON DATABASE siege TO siege_web, siege_api, siege_backup;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO siege_web, siege_api, siege_backup;
CREATE TABLE IF NOT EXISTS public.records (id text PRIMARY KEY, value text NOT NULL);
INSERT INTO public.records (id, value) VALUES ('welcome', :'fixture_value')
    ON CONFLICT (id) DO NOTHING;
GRANT SELECT ON public.records TO siege_web, siege_api, siege_backup;
GRANT INSERT ON public.records TO siege_web;
COMMIT;
