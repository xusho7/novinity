import unittest
from uuid import UUID
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient

from backend.api.app import app
from backend.auth.supabase import require_application_user
from backend.api.resume import MAX_PDF_BYTES


def fictional_resume(**pdf_options):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 110), "Fictional role: Example Engineer")
        page.insert_text((72, 70), "Alex Example")
        page = document.new_page()
        page.insert_text((72, 70), "Fictional project: Sample Tracker")
        return document.tobytes(**pdf_options)


class ResumeExtractionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(app.dependency_overrides, {require_application_user: lambda: UUID(int=1)}))

    def upload(self, content, filename="fictional-resume.pdf"):
        with TestClient(app) as client:
            return client.post(
                "/resume/extract", files={"file": (filename, content, "application/pdf")}
            )

    def test_extracts_all_pages_in_reading_order(self):
        response = self.upload(fictional_resume(), "fictional-resume.bin")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        result = response.json()
        self.assertEqual(set(result), {"filename", "page_count", "extracted_text"})
        self.assertEqual(result["filename"], "fictional-resume.bin")
        self.assertEqual(result["page_count"], 2)
        lines = [line.strip() for line in result["extracted_text"].splitlines() if line.strip()]
        self.assertEqual(lines, [
            "Alex Example",
            "Fictional role: Example Engineer",
            "Fictional project: Sample Tracker",
        ])

    def test_rejects_file_over_five_megabytes(self):
        response = self.upload(b"%PDF-" + b" " * (MAX_PDF_BYTES - 4))
        self.assertEqual(response.status_code, 413)
        self.assertIn("5 MB", response.json()["detail"])

    def test_rejects_non_pdf_even_with_pdf_name_and_content_type(self):
        response = self.upload(b"This is not a PDF.")
        self.assertEqual(response.status_code, 422)
        self.assertIn("not a PDF", response.json()["detail"])

    def test_rejects_unreadable_pdf(self):
        response = self.upload(b"%PDF-1.7\nThis PDF is corrupt.")
        self.assertEqual(response.status_code, 422)
        self.assertIn("unreadable", response.json()["detail"])

    def test_rejects_empty_upload(self):
        response = self.upload(b"")
        self.assertEqual(response.status_code, 422)
        self.assertIn("empty", response.json()["detail"])

    def test_rejects_pdf_with_no_extractable_text(self):
        with pymupdf.open() as document:
            document.new_page()
            self.assert_no_extractable_text(document.tobytes())
            page = document[0]
            pixel = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1, 1), False)
            pixel.clear_with(128)
            page.insert_image(pymupdf.Rect(72, 72, 144, 144), pixmap=pixel)
            self.assert_no_extractable_text(document.tobytes())

    def assert_no_extractable_text(self, content):
        response = self.upload(content)
        self.assertEqual(response.status_code, 422)
        self.assertIn("no extractable text", response.json()["detail"])

    def test_rejects_encryption_even_with_empty_user_password(self):
        for password in ("fictional-password", ""):
            with self.subTest(password=password):
                response = self.upload(fictional_resume(
                    encryption=pymupdf.PDF_ENCRYPT_AES_256,
                    owner_pw="fictional-owner-password",
                    user_pw=password,
                ))
                self.assertEqual(response.status_code, 422)
                self.assertIn("encrypted", response.json()["detail"])
