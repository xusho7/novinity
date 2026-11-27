"""Read-only PostgreSQL vocabulary for resume privacy context."""

from functools import lru_cache
from time import monotonic

import psycopg

from backend.db.database import connect_db


@lru_cache(maxsize=1)
def _terms_for_interval(interval):
    try:
        with connect_db(connect_timeout=2, options="-c statement_timeout=1000") as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT canonical_term, aliases, context_keywords, is_ambiguous "
                    "FROM public.technical_terms ORDER BY id"
                )
                rows = cursor.fetchall()
    except (KeyError, psycopg.Error):
        # Missing configuration, migration, or database. Resume detection still runs.
        return {}
    terms = {}
    collisions = set()
    for canonical, aliases, context, ambiguous in rows:
        for term in (canonical, *aliases):
            key = " ".join(term.casefold().split())
            if key in terms and terms[key][0] != canonical:
                collisions.add(key)
            terms[key] = (canonical, tuple(context), ambiguous)
    return {key: (context, ambiguous) for key, (_, context, ambiguous) in terms.items()
            if key and key not in collisions}


def technical_terms():
    return _terms_for_interval(int(monotonic() // 60))
