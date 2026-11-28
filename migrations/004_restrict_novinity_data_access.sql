BEGIN;

SET LOCAL lock_timeout = '5s';

-- The migration runner provisions novinity_app before applying this file.
REVOKE ALL ON TABLE public.applications, public.technical_terms FROM PUBLIC;
REVOKE ALL ON SEQUENCE public.applications_id_seq, public.technical_terms_id_seq FROM PUBLIC;
DO $$
DECLARE
    api_role name;
BEGIN
    FOR api_role IN SELECT rolname FROM pg_roles
        WHERE rolname IN ('anon', 'authenticated', 'service_role')
    LOOP
        EXECUTE format('REVOKE ALL ON TABLE public.applications, public.technical_terms FROM %I', api_role);
        EXECUTE format('REVOKE ALL ON SEQUENCE public.applications_id_seq, public.technical_terms_id_seq FROM %I', api_role);
        IF has_table_privilege(api_role, 'public.applications', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
          OR has_table_privilege(api_role, 'public.technical_terms', 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
          OR has_any_column_privilege(api_role, 'public.applications', 'SELECT,INSERT,UPDATE,REFERENCES')
          OR has_any_column_privilege(api_role, 'public.technical_terms', 'SELECT,INSERT,UPDATE,REFERENCES')
        THEN
            RAISE EXCEPTION 'Unexpected effective privileges for a Supabase Data API role';
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.technical_terms ENABLE ROW LEVEL SECURITY;

GRANT USAGE ON SCHEMA public TO novinity_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.applications TO novinity_app;
GRANT SELECT ON public.technical_terms TO novinity_app;

-- FastAPI is the trusted application client and scopes application queries by owner_id.
-- Browser-facing Supabase roles have no policy on either table.
CREATE POLICY novinity_application_backend ON public.applications
    FOR ALL TO novinity_app USING (true) WITH CHECK (true);
CREATE POLICY novinity_terminology_backend ON public.technical_terms
    FOR SELECT TO novinity_app USING (true);

COMMIT;
