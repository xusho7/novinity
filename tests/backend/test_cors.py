import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.api.app import NovinityAPI, app
from backend.api.cors import configure_cors


ALLOWED = "https://frontend.example"
PREFLIGHT = {
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "authorization,content-type",
}


class CorsTests(unittest.TestCase):
    def client(self, origins):
        candidate = NovinityAPI()
        candidate.include_router(app.router)
        with patch.dict(os.environ, {"NOVINITY_CORS_ORIGINS": origins}):
            configure_cors(candidate)
        return TestClient(candidate)

    def test_configured_origin_passes_preflight_but_still_needs_authentication(self):
        with self.client(f"{ALLOWED}, https://second.example") as client:
            for origin in (ALLOWED, "https://second.example"):
                with self.subTest(origin=origin):
                    response = client.options("/resume/review", headers={**PREFLIGHT, "Origin": origin})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["access-control-allow-origin"], origin)
                    self.assertNotIn("access-control-allow-credentials", response.headers)

            response = client.get("/applications", headers={"Origin": ALLOWED})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["access-control-allow-origin"], ALLOWED)

    def test_other_origins_are_denied(self):
        with self.client(ALLOWED) as client:
            for origin in ("https://other.example", f"{ALLOWED}.other.example", "null"):
                with self.subTest(origin=origin):
                    response = client.options("/resume/review", headers={**PREFLIGHT, "Origin": origin})
                    self.assertEqual(response.status_code, 400)
                    self.assertNotIn("access-control-allow-origin", response.headers)

    def test_without_cors_the_local_proxy_can_still_make_same_origin_requests(self):
        with self.client("") as client:
            self.assertEqual(client.get("/hello").status_code, 200)
            response = client.get("/hello", headers={"Origin": ALLOWED})
            self.assertNotIn("access-control-allow-origin", response.headers)

    def test_invalid_configuration_fails_closed(self):
        for origin in ("*", "https://*.example", "https://frontend.example/", "http://frontend.example", "https://user@frontend.example"):
            with self.subTest(origin=origin), self.assertRaisesRegex(ValueError, "NOVINITY_CORS_ORIGINS"):
                self.client(origin)
