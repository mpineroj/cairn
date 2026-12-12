"""Offline tests for the public HTTP full-text recovery path."""

import importlib.util
import tempfile
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fulltext_recover", HERE / "fulltext_recover.py")
recover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recover)


class RecoveryTests(unittest.TestCase):
    def test_extracts_pdf_links_from_landing_page(self):
        html = (b'<meta name="citation_pdf_url" content="/article.pdf">'
                b'<a href="/download?id=12" title="Download PDF">Get it</a>'
                b'<iframe src="https://files.test/embedded.pdf"></iframe>')
        self.assertEqual(recover.html_pdf_links(html, "https://example.test/paper"), [
            "https://example.test/article.pdf", "https://example.test/download?id=12",
            "https://files.test/embedded.pdf",
        ])

    def test_rejects_wrong_document_then_saves_matching_pdf(self):
        row = {"openalex_id": "https://openalex.org/W42", "title": "Field biodiversity responses", "doi": "",
               "best_url": "https://example.test/paper", "best_source": "openalex", "set": "heldout", "final_label": "1"}
        responses = {
            "https://example.test/paper": (200, "text/html", b'<a href="/agreement.pdf">PDF</a><a href="/paper.pdf">PDF</a>'),
            "https://example.test/agreement.pdf": (200, "application/pdf", b"%PDF-wrong"),
            "https://example.test/paper.pdf": (200, "application/pdf", b"%PDF-correct"),
        }
        def request(url, _timeout):
            status, ctype, body = responses[url]
            return status, url, ctype, body
        def verifier(data, _title):
            return ("valid_pdf", 2, 1.0) if data == b"%PDF-correct" else ("title_mismatch", 2, 0.0)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            result = recover.recover(row, {}, {}, folder, request=request, verifier=verifier)
            self.assertEqual(result["status"], "recovered")
            self.assertEqual((folder / "W42.pdf").read_bytes(), b"%PDF-correct")
            self.assertEqual([a["result"] for a in result["attempts"]], ["html", "title_mismatch", "valid_pdf"])

    def test_existing_paper_needs_no_requests(self):
        row = {"openalex_id": "https://openalex.org/W42", "title": "Any", "best_url": "https://example.test/a.pdf"}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "W42.xml").write_text("<article/>")
            result = recover.recover(row, {}, {}, folder, request=lambda *_: self.fail("requested"))
            self.assertEqual((result["status"], result["file"]), ("kept", "W42.xml"))

    def test_title_coverage_rejects_unrelated_document(self):
        class Page:
            def __init__(self, text): self.text = text
            def extract_text(self): return self.text
        class Reader:
            pages = [Page("End user agreement for the repository")]
        self.assertEqual(recover.title_coverage("Field biodiversity responses", Reader()), 0.0)

    def test_matching_short_pdf_is_rejected_as_not_full_text(self):
        class Page:
            def extract_text(self): return "Field biodiversity responses. " + "summary " * 100
        with mock.patch.object(recover, "PdfReader", return_value=type("Reader", (), {"pages": [Page()]})()):
            self.assertEqual(recover.verify_pdf(b"%PDF-fake", "Field biodiversity responses"),
                             ("low_text", 1, 1.0))

    def test_supplementary_pdf_link_is_skipped(self):
        self.assertTrue(recover.supplementary_pdf_url("https://static-content.springer.com/esm/a/MOESM1_ESM.pdf"))
        self.assertFalse(recover.supplementary_pdf_url("https://example.org/article.pdf"))


if __name__ == "__main__":
    unittest.main()
