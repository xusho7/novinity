BEGIN;

SET LOCAL lock_timeout = '5s';

CREATE TABLE novinity_admin.theirstack_reservations (
    kind text NOT NULL CHECK (kind IN ('search', 'location')),
    credits integer NOT NULL CHECK (credits > 0),
    expires_at timestamptz NOT NULL
);
CREATE INDEX theirstack_reservations_expiry_idx
    ON novinity_admin.theirstack_reservations (expires_at);

-- The runtime may reserve credits, but it cannot read or reset the ledger.
CREATE FUNCTION novinity_admin.reserve_theirstack(request_kind text, amount integer, budget integer)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    cutoff timestamptz;
BEGIN
    IF request_kind IS NULL OR request_kind NOT IN ('search', 'location')
        OR amount IS NULL OR budget IS NULL OR amount < 1 OR amount > budget OR budget > 200
        OR (request_kind = 'location' AND (amount <> 1 OR budget <> 24))
    THEN
        RAISE EXCEPTION 'Invalid TheirStack reservation';
    END IF;

    PERFORM pg_advisory_xact_lock(1837733409, 946895428);
    cutoff := clock_timestamp();
    DELETE FROM novinity_admin.theirstack_reservations WHERE expires_at <= cutoff;
    IF (SELECT coalesce(sum(credits), 0) FROM novinity_admin.theirstack_reservations
        WHERE kind = request_kind) + amount > budget THEN
        RETURN false;
    END IF;

    INSERT INTO novinity_admin.theirstack_reservations (kind, credits, expires_at)
    VALUES (request_kind, amount, cutoff + interval '24 hours');
    RETURN true;
END
$$;

REVOKE ALL ON FUNCTION novinity_admin.reserve_theirstack(text, integer, integer) FROM PUBLIC;
REVOKE ALL ON TABLE novinity_admin.theirstack_reservations FROM PUBLIC, novinity_app;
DO $$
DECLARE
    api_role name;
BEGIN
    FOR api_role IN SELECT rolname FROM pg_roles
        WHERE rolname IN ('anon', 'authenticated', 'service_role')
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION novinity_admin.reserve_theirstack(text, integer, integer) FROM %I', api_role);
        EXECUTE format('REVOKE ALL ON TABLE novinity_admin.theirstack_reservations FROM %I', api_role);
    END LOOP;
END
$$;

GRANT USAGE ON SCHEMA novinity_admin TO novinity_app;
GRANT EXECUTE ON FUNCTION novinity_admin.reserve_theirstack(text, integer, integer) TO novinity_app;

COMMIT;
