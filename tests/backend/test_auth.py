"""Exercise authentication in-process with synthetic keys and no network."""

from contextlib import closing, contextmanager
import sqlite3
from time import time
import unittest
from unittest.mock import patch
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient
import jwt
from psycopg import sql

import backend.api.app as api
from backend.auth.supabase import signing_keys


PROJECT = "https://abcdefghijklmnopqrst.supabase.co"
ISSUER = f"{PROJECT}/auth/v1"
USER = UUID(int=1)


class IsolatedApplicationDatabase:
    """Run the production queries against fictional rows without reaching PostgreSQL."""

    def __init__(self):
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.row_factory = lambda cursor, row: dict(zip(
            (column[0] for column in cursor.description), row,
        ))
        self.connection.execute(
            "CREATE TABLE applications (id INTEGER PRIMARY KEY, company TEXT, position TEXT, "
            "status TEXT, date_applied TEXT, expected_response TEXT, owner_id TEXT)"
        )
        self.connection.execute("INSERT INTO applications (company) VALUES ('Legacy fixture')")
        self.connection.commit()

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, *error):
        return self.connection.__exit__(*error)

    def close(self):
        # Keep the shared in-memory database alive across requests.
        pass

    @contextmanager
    def cursor(self, *, row_factory):
        with closing(self.connection.cursor()) as cursor:
            yield self.Cursor(cursor)

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def execute(self, query, parameters):
            if isinstance(query, sql.Composable):
                query = query.as_string()
            self.cursor.execute(query.replace("%s", "?"), tuple(
                str(value) if isinstance(value, UUID) else value for value in parameters
            ))

        def fetchone(self):
            return self.cursor.fetchone()

        def fetchall(self):
            return self.cursor.fetchall()


class ApplicationAuthTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {
            "SUPABASE_URL": PROJECT, "SUPABASE_JWT_ALGORITHM": "ES256",
        }))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("External request blocked")))
        signing_keys.cache_clear()
        self.addCleanup(signing_keys.cache_clear)
        self.signer = ec.generate_private_key(ec.SECP256R1())
        self.signing_key = self.jwk(self.signer, "ES256")
        self.jwks = self.enterContext(patch.object(
            jwt.PyJWKClient, "fetch_data", return_value={"keys": [self.signing_key]},
        ))
        self.db = self.enterContext(patch("backend.api.app.connect_db"))
        self.client = self.enterContext(TestClient(api.app))
        self.payload = {"company": "Fictional Co", "position": "Assistant", "status": "applied"}

    @staticmethod
    def jwk(private_key, algorithm):
        data = jwt.get_algorithm_by_name(algorithm).to_jwk(private_key.public_key(), as_dict=True)
        return {**data, "alg": algorithm, "kid": "test-key", "use": "sig"}

    def token(self, *, key=None, algorithm="ES256", kid="test-key", **overrides):
        claims = {"iss": ISSUER, "aud": "authenticated", "exp": int(time()) + 60,
                  "sub": str(USER), "role": "authenticated", **overrides}
        return jwt.encode(claims, key or self.signer, algorithm=algorithm, headers={"kid": kid})

    def assert_unauthorized(self, response):
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"detail": "A valid sign-in is required."})
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        self.db.assert_not_called()

    def test_all_application_routes_require_a_bearer_token(self):
        for method, path, body in (
            ("GET", "/applications", None), ("POST", "/applications", self.payload),
            ("PATCH", "/applications/1", {"status": "interview"}), ("DELETE", "/applications/1", None),
        ):
            with self.subTest(method=method):
                self.assert_unauthorized(self.client.request(method, path, json=body, headers={"x-user-id": str(USER)}))
        self.jwks.assert_not_called()

    def test_malformed_or_invalid_tokens_never_reach_database(self):
        untrusted = ec.generate_private_key(ec.SECP256R1())
        for name, token in (
            ("malformed", "not-a-jwt"), ("invalid signature", self.token(key=untrusted)),
            ("expired", self.token(exp=int(time()) - 5)),
            ("wrong issuer", self.token(iss=ISSUER + "/other")),
            ("wrong audience", self.token(aud="anon")),
            ("invalid UUID", self.token(sub="not-a-uuid")),
            ("wrong role", self.token(role="service_role")),
            ("anonymous", self.token(is_anonymous=True)),
            ("unknown key", self.token(kid="unknown")),
            ("future validity", self.token(nbf=int(time()) + 60)),
            ("wrong algorithm", self.token(key=b"x" * 32, algorithm="HS256")),
        ):
            with self.subTest(case=name):
                self.assert_unauthorized(self.client.get("/applications", headers={"Authorization": f"Bearer {token}"}))

    def test_invalid_and_expired_tokens_cannot_write(self):
        for token in ("invalid", self.token(exp=int(time()) - 5)):
            for method, path, body in (
                ("POST", "/applications", self.payload),
                ("PATCH", "/applications/1", {"status": "interview"}),
                ("DELETE", "/applications/1", None),
            ):
                with self.subTest(method=method):
                    self.assert_unauthorized(self.client.request(
                        method, path, json=body, headers={"Authorization": f"Bearer {token}"},
                    ))

    def test_signed_users_are_isolated_by_the_database_in_both_directions(self):
        store = IsolatedApplicationDatabase()
        self.addCleanup(store.connection.close)
        self.db.return_value = store
        users = (USER, UUID(int=2))
        records = []

        def send(user, method, path="/applications", **kwargs):
            other = users[1] if user == users[0] else users[0]
            return self.client.request(method, path, headers={
                "Authorization": f"Bearer {self.token(sub=str(user))}",
                "X-User-Id": str(other),
            }, **kwargs)

        for index, user in enumerate(users):
            other = users[1 - index]
            for field in ("user_id", "owner_id"):
                forged = send(user, "POST", json={**self.payload, field: str(other)})
                self.assertEqual(forged.status_code, 422)
            created = send(user, "POST", json={**self.payload, "company": f"Fictional Co {index}"})
            self.assertEqual(created.status_code, 201)
            records.append(created.json())

        for index, user in enumerate(users):
            own = records[index]
            other_id = records[1 - index]["id"]
            own_path = f"/applications/{own['id']}"
            self.assertEqual(send(user, "GET", params={"owner_id": str(users[1 - index])}).json(), [own])
            for target in (1, other_id):
                with self.subTest(user=index, target=target):
                    path = f"/applications/{target}"
                    self.assertEqual(send(user, "PATCH", path, json={"status": "rejected"}).status_code, 404)
                    self.assertEqual(send(user, "DELETE", path).status_code, 404)
            for field in ("user_id", "owner_id"):
                forged = send(user, "PATCH", own_path, json={field: str(users[1 - index])})
                self.assertEqual(forged.status_code, 422)

        for user, original in zip(users, records):
            # Check the full record after both users have tried to change or delete it.
            self.assertEqual(send(user, "GET").json(), [original])
            path = f"/applications/{original['id']}"
            updated = send(user, "PATCH", path, json={"status": "interview"})
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(send(user, "GET").json(), [{**original, "status": "interview"}])
            self.assertEqual(send(user, "DELETE", path).status_code, 204)
            self.assertEqual(send(user, "GET").json(), [])

        self.assertEqual(store.connection.execute(
            "SELECT company, status, owner_id FROM applications"
        ).fetchall(), [{"company": "Legacy fixture", "status": None, "owner_id": None}])

    def test_verified_es256_token_reaches_the_existing_handler(self):
        token = self.token()
        self.db.return_value.cursor.return_value.__enter__.return_value.fetchall.return_value = []
        response = self.client.get("/applications", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200)
        self.db.assert_called_once()

    def test_configured_rs256_uses_matching_public_key(self):
        signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = self.token(key=signer, algorithm="RS256")
        self.jwks.return_value = {"keys": [self.jwk(signer, "RS256")]}
        self.db.return_value.cursor.return_value.__enter__.return_value.fetchall.return_value = []
        with patch.dict("os.environ", {"SUPABASE_JWT_ALGORITHM": "RS256"}):
            response = self.client.get("/applications", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200)
        self.db.assert_called_once()

    def test_unconfigured_or_legacy_signing_fails_closed(self):
        token = self.token()
        for algorithm in ("", "HS256"):
            with self.subTest(algorithm=algorithm), patch.dict("os.environ", {"SUPABASE_JWT_ALGORITHM": algorithm}):
                self.assert_unauthorized(self.client.get("/applications", headers={"Authorization": f"Bearer {token}"}))
        self.jwks.assert_not_called()

    def test_unavailable_signing_keys_fail_closed_without_logging_exception_details(self):
        token = self.token()
        self.jwks.side_effect = jwt.PyJWKClientConnectionError("fictional credential in exception")
        with self.assertLogs("uvicorn.error", level="WARNING") as logs:
            self.assert_unauthorized(self.client.get("/applications", headers={"Authorization": f"Bearer {token}"}))
        self.assertEqual(logs.output, ["WARNING:uvicorn.error:Supabase signing keys could not be fetched."])

    def test_rejected_claims_do_not_log_token_details(self):
        for claims in (
            {"iss": "private-fictional-issuer"},
            {"aud": "private-fictional-audience"},
            {"sub": None},
            {"sub": "private-fictional-user"},
            {"role": "private-fictional-role"},
            {"is_anonymous": True},
            {"exp": None},
            {"exp": str(int(time()) + 60)},
            {"iat": "private-fictional-time"},
            {"nbf": int(time()) + 60},
            {"jti": 123},
        ):
            with self.subTest(fields=tuple(claims)), self.assertNoLogs("uvicorn.error", level="DEBUG"):
                token = self.token(**claims)
                self.assert_unauthorized(self.client.get(
                    "/applications", headers={"Authorization": f"Bearer {token}"},
                ))
