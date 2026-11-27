BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE public.applications ADD COLUMN owner_id uuid;
CREATE INDEX applications_owner_id_idx ON public.applications (owner_id);

COMMIT;
