import re

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from backend.config import required_setting, setting

APPLICATION_FIELDS = ("company", "position", "status", "date_applied", "expected_response")
APPLICATION_COLUMNS = "id, " + ", ".join(APPLICATION_FIELDS)

def connect_db(**options):
    host = setting("DB_HOST", "localhost").strip()
    if not host:
        raise psycopg.OperationalError("NOVINITY_DB_HOST must not be empty.")

    local = host.lower() in {"localhost", "127.0.0.1", "::1"}
    if local:
        dbname = setting("DB_NAME", "careerforge_db")
        user = setting("DB_USER", "postgres")
    else:
        dbname = required_setting("DB_NAME")
        user = required_setting("DB_USER")
    password = required_setting("DB_PASSWORD")
    if not dbname.strip() or not user.strip() or not password:
        raise psycopg.OperationalError("Database name, user, and password must not be empty.")

    port = setting("DB_PORT", "5432")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise psycopg.OperationalError("NOVINITY_DB_PORT must be a valid TCP port.")

    tls = {}
    mode = setting("DB_SSLMODE")
    root_cert = setting("DB_SSLROOTCERT")
    if not local:
        if mode not in (None, "verify-full"):
            raise psycopg.OperationalError("Remote PostgreSQL requires sslmode=verify-full.")
        if root_cert is not None and not root_cert.strip():
            raise psycopg.OperationalError("NOVINITY_DB_SSLROOTCERT must not be empty.")
        # Force TLS even on hosts where libpq could negotiate GSS encryption.
        tls = {"sslmode": "verify-full", "sslrootcert": root_cert or "system", "gssencmode": "disable"}
    else:
        if mode:
            tls["sslmode"] = mode
        if root_cert:
            tls["sslrootcert"] = root_cert

    return psycopg.connect(
        dbname=dbname,
        user=user,
        host=host,
        port=int(port),
        password=password,
        **tls,
        **options,
    )


def get_applications(connection, owner_id):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"SELECT {APPLICATION_COLUMNS} FROM applications WHERE owner_id = %s;",
            (owner_id,),
        )
        return cursor.fetchall()


def database_value(field, value):
    # The existing expected_response column is text, rather than a PostgreSQL date.
    if field == "expected_response" and value is not None:
        return value.isoformat()
    return value


def create_application(connection, owner_id, values):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            f"""
            INSERT INTO applications (company, position, status, date_applied, expected_response, owner_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING {APPLICATION_COLUMNS};
            """,
            tuple(database_value(field, values[field]) for field in APPLICATION_FIELDS) + (owner_id,),
        )
        return cursor.fetchone()


def update_application(connection, application_id, owner_id, values):
    if not values or any(field not in APPLICATION_FIELDS for field in values):
        raise ValueError("Provide supported application fields")
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(field)) for field in values
    )
    query = sql.SQL(
        "UPDATE applications SET {} WHERE id = %s AND owner_id = %s RETURNING {};"
    ).format(assignments, sql.SQL(APPLICATION_COLUMNS))
    parameters = tuple(database_value(field, value) for field, value in values.items())
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(query, parameters + (application_id, owner_id))
        return cursor.fetchone()


def delete_application(connection, application_id, owner_id):
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "DELETE FROM applications WHERE id = %s AND owner_id = %s RETURNING id;",
            (application_id, owner_id),
        )
        return cursor.fetchone()
