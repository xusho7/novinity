import os
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

APPLICATION_FIELDS = ("company", "position", "status", "date_applied", "expected_response")
APPLICATION_COLUMNS = "id, " + ", ".join(APPLICATION_FIELDS)

def connect_db(**options):
    return psycopg.connect(
        dbname="careerforge_db",
        user="postgres",
        host="localhost",
        port=5432,
        password=os.environ["CAREERFORGE_DB_PASSWORD"],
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
