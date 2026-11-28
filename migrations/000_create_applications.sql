BEGIN;

SET LOCAL lock_timeout = '5s';

-- Baseline schema for an empty database. Migration 001 adds ownership.
CREATE TABLE public.applications (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company varchar(100) NOT NULL,
    "position" varchar(150) NOT NULL,
    status varchar(50) NOT NULL,
    date_applied date,
    expected_response varchar(100)
);

COMMIT;
