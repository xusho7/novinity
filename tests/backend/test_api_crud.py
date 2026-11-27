"""Isolated HTTP and SQL tests: no PostgreSQL connection or real records are used."""

import asyncio
from datetime import date
import json
import unittest
from unittest.mock import MagicMock, patch
from uuid import UUID

import psycopg

import backend.api.app as api
import backend.db.database as database
from backend.auth.supabase import require_application_user

USER_A = UUID(int=1)
USER_B = UUID(int=2)
RESPONSE_COLUMNS = "id, company, position, status, date_applied, expected_response"


def request(method, path, payload=None):
    """Send an HTTP-shaped request directly to FastAPI without opening a port."""
    async def run():
        messages = []

        async def receive():
            return {
                "type": "http.request",
                "body": json.dumps(payload).encode() if payload is not None else b"",
                "more_body": False,
            }

        async def send(message):
            messages.append(message)

        await api.app(
            {
                "type": "http", "asgi": {"version": "3.0"},
                "http_version": "1.1", "method": method, "scheme": "http",
                "path": path, "raw_path": path.encode(), "query_string": b"",
                "root_path": "", "headers": [(b"content-type", b"application/json")],
                "client": ("127.0.0.1", 1234), "server": ("test", 80),
            },
            receive,
            send,
        )
        status = next(m["status"] for m in messages if m["type"] == "http.response.start")
        body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return status, json.loads(body) if body else None

    return asyncio.run(run())


class FakeConnection:
    """Simulate Psycopg's connection context without touching a database."""

    def __init__(self):
        self.cursor_mock = MagicMock()
        self.cursor_mock.__enter__.return_value = self.cursor_mock
        self.committed = False
        self.rolled_back = False
        self.closed = False

    def cursor(self, **kwargs):
        return self.cursor_mock

    def __enter__(self):
        return self

    def __exit__(self, error_type, error, traceback):
        self.committed = error_type is None
        self.rolled_back = error_type is not None
        self.closed = True

    def close(self):
        self.closed = True


class CrudTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(api.app.dependency_overrides, {
            require_application_user: lambda: USER_A,
        }))
        self.connection = FakeConnection()
        self.connect_patch = patch.object(api, "connect_db", return_value=self.connection)
        self.connect = self.connect_patch.start()
        self.addCleanup(self.connect_patch.stop)
        self.payload = {
            "company": " Example Co ", "position": "Developer", "status": "applied",
            "date_applied": "2026-11-17", "expected_response": "2026-12-01",
        }
        self.record = {
            "id": 123, **self.payload, "company": "Example Co",
            "date_applied": date(2026, 11, 17),
        }
        self.connection.cursor_mock.fetchone.return_value = self.record

    def assert_saved_and_closed(self):
        self.assertTrue(self.connection.committed)
        self.assertFalse(self.connection.rolled_back)
        self.assertTrue(self.connection.closed)

    def test_create_returns_201_json_and_parameterized_insert_without_id(self):
        status, body = request("POST", "/applications", self.payload)
        self.assertEqual(status, 201)
        self.assertEqual(body["id"], 123)
        self.assertEqual(body["date_applied"], "2026-11-17")
        query, parameters = self.connection.cursor_mock.execute.call_args.args
        columns = query.split("(", 1)[1].split(")", 1)[0].split(", ")
        self.assertNotIn("id", columns)
        self.assertIn("owner_id", columns)
        self.assertIn(f"RETURNING {RESPONSE_COLUMNS};", query)
        self.assertEqual(parameters, ("Example Co", "Developer", "applied", date(2026, 11, 17), "2026-12-01", USER_A))
        self.assert_saved_and_closed()

    def test_create_optional_dates_default_to_null(self):
        status, _ = request("POST", "/applications", {"company": "Co", "position": "Dev", "status": "applied"})
        self.assertEqual(status, 201)
        self.assertEqual(self.connection.cursor_mock.execute.call_args.args[1][-3:], (None, None, USER_A))

    def test_invalid_creation_never_opens_connection(self):
        for changes in [
            {"company": " "}, {"position": None}, {"status": ""},
            {"date_applied": "2026-02-30"}, {"expected_response": "tomorrow"},
            {"id": 10}, {"unexpected": "value"}, {"owner_id": str(USER_B)},
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(request("POST", "/applications", {**self.payload, **changes})[0], 422)
        self.assertEqual(request("POST", "/applications", {})[0], 422)
        self.connect.assert_not_called()

    def test_patch_updates_only_supplied_fields_and_can_clear_date(self):
        status, _ = request("PATCH", "/applications/123", {"status": "interview", "expected_response": None})
        self.assertEqual(status, 200)
        query, parameters = self.connection.cursor_mock.execute.call_args.args
        self.assertEqual(query.as_string(),
                         'UPDATE applications SET "status" = %s, "expected_response" = %s '
                         f"WHERE id = %s AND owner_id = %s RETURNING {RESPONSE_COLUMNS};")
        self.assertEqual(parameters, ("interview", None, 123, USER_A))
        self.assert_saved_and_closed()

    def test_invalid_patch_never_opens_connection(self):
        for payload in [
            {}, {"company": None}, {"position": None}, {"status": None}, {"status": " "},
            {"id": 2}, {"date_applied": "bad"}, {"owner_id": str(USER_B)},
        ]:
            with self.subTest(payload=payload):
                self.assertEqual(request("PATCH", "/applications/123", payload)[0], 422)
        self.connect.assert_not_called()

    def test_patch_missing_record_returns_404_and_rolls_back(self):
        self.connection.cursor_mock.fetchone.return_value = None
        self.assertEqual(request("PATCH", "/applications/123", {"status": "interview"})[0], 404)
        self.assertTrue(self.connection.rolled_back)
        self.assertTrue(self.connection.closed)

    def test_delete_returns_204_with_no_body(self):
        self.assertEqual(request("DELETE", "/applications/123"), (204, None))
        self.assertEqual(self.connection.cursor_mock.execute.call_args.args, (
            "DELETE FROM applications WHERE id = %s AND owner_id = %s RETURNING id;", (123, USER_A),
        ))
        self.assert_saved_and_closed()

    def test_delete_missing_record_returns_404(self):
        self.connection.cursor_mock.fetchone.return_value = None
        self.assertEqual(request("DELETE", "/applications/123")[0], 404)
        self.assertTrue(self.connection.rolled_back)
        self.assertTrue(self.connection.closed)

    def test_invalid_path_id_never_opens_connection(self):
        for value in ["0", "-1", "abc"]:
            for method in ["PATCH", "DELETE"]:
                with self.subTest(value=value, method=method):
                    self.assertEqual(request(method, "/applications/" + value, {"status": "interview"})[0], 422)
        self.connect.assert_not_called()

    def test_database_errors_are_safe_and_close_connection(self):
        for error, expected in [(psycopg.IntegrityError, 409), (psycopg.OperationalError, 503), (psycopg.ProgrammingError, 500)]:
            for method, path, payload in [("POST", "/applications", self.payload), ("PATCH", "/applications/123", {"status": "interview"}), ("DELETE", "/applications/123", None)]:
                with self.subTest(error=error, method=method):
                    self.connection.cursor_mock.execute.side_effect = error("private database details")
                    status, body = request(method, path, payload)
                    self.assertEqual(status, expected)
                    self.assertNotIn("private", json.dumps(body))
                    self.assertTrue(self.connection.closed)
                    self.assertTrue(self.connection.rolled_back)
                    self.assertFalse(self.connection.committed)

    def test_connection_failure_returns_safe_503(self):
        for error in [KeyError("private setting"), psycopg.OperationalError("private details")]:
            with self.subTest(error=type(error)):
                self.connect.side_effect = error
                status, body = request("POST", "/applications", self.payload)
                self.assertEqual(status, 503)
                self.assertNotIn("private", json.dumps(body))

    def test_commit_failure_does_not_report_success(self):
        connection = MagicMock()
        connection.__enter__.return_value = self.connection
        connection.__exit__.side_effect = psycopg.OperationalError("private details")
        self.connect.return_value = connection
        self.assertEqual(request("POST", "/applications", self.payload)[0], 503)

    def test_sql_injection_text_is_a_parameter(self):
        value = "Example'); DROP TABLE applications; --"
        status, _ = request("POST", "/applications", {**self.payload, "company": value})
        self.assertEqual(status, 201)
        query, parameters = self.connection.cursor_mock.execute.call_args.args
        self.assertNotIn(value, query)
        self.assertEqual(parameters[0], value)

    def test_get_and_hello_keep_existing_behavior(self):
        self.assertEqual(request("GET", "/hello"), (200, {"message": "Hello from CareerForge!"}))
        self.connection.cursor_mock.fetchall.return_value = [self.record]
        status, body = request("GET", "/applications")
        self.assertEqual(status, 200)
        self.assertEqual(body[0]["id"], 123)
        self.assertTrue(self.connection.closed)
        self.connection.cursor_mock.execute.assert_called_once_with(
            f"SELECT {RESPONSE_COLUMNS} FROM applications WHERE owner_id = %s;", (USER_A,),
        )

    def test_two_users_scope_reads_writes_and_cross_user_requests(self):
        cursor = self.connection.cursor_mock
        with patch.dict(api.app.dependency_overrides, {require_application_user: lambda: USER_B}):
            self.assertEqual(request("POST", "/applications", self.payload)[0], 201)
            self.assertEqual(cursor.execute.call_args.args[1][-1], USER_B)
            cursor.fetchall.return_value = [self.record]
            self.assertEqual(request("GET", "/applications")[1][0]["id"], 123)
            self.assertEqual(cursor.execute.call_args.args[1], (USER_B,))

        cursor.fetchall.return_value = []
        cursor.fetchone.return_value = None
        self.assertEqual(request("GET", "/applications"), (200, []))
        self.assertEqual(cursor.execute.call_args.args[1], (USER_A,))
        self.assertEqual(request("PATCH", "/applications/123", {"status": "rejected"})[0], 404)
        self.assertEqual(cursor.execute.call_args.args[1][-2:], (123, USER_A))
        self.assertEqual(request("DELETE", "/applications/123")[0], 404)
        self.assertEqual(cursor.execute.call_args.args[1], (123, USER_A))

    def test_update_helper_rejects_unknown_columns(self):
        for values in [{}, {"id": 2}, {"owner_id": USER_B}, {"status = NULL; --": "x"}]:
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    database.update_application(self.connection, 123, USER_A, values)
        self.connection.cursor_mock.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
