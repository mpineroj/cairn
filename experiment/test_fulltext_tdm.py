"""Offline checks for publisher TDM request and full-text validation."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fulltext_tdm", HERE / "fulltext_tdm.py")
tdm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tdm)


class TdmTests(unittest.TestCase):
    def test_provider_routes_and_credential_headers(self):
        self.assertEqual([tdm.provider_for(x) for x in ("10.1016/a", "10.1111/b", "10.1007/c", "10.9999/d")],
                         ["elsevier", "wiley", "springer", ""])
        request = tdm.request_for("elsevier", "10.1016/a", {"key": "secret", "insttoken": "institution"})
        self.assertIn("view=FULL", request.full_url)
        self.assertEqual(request.get_header("X-els-apikey"), "secret")
        self.assertEqual(request.get_header("X-els-insttoken"), "institution")
        request = tdm.request_for("wiley", "10.1111/b", {"token": "token"})
        self.assertEqual(request.get_header("Wiley-tdm-client-token"), "token")

    def test_xml_requires_article_body_and_title(self):
        good = ("<response><title>Farming biodiversity outcomes</title><body>" +
                "result " * 600 + "</body></response>").encode()
        verdict, payload, words, coverage = tdm.validate_xml(good, "Farming biodiversity outcomes", "10.1016/a", "elsevier")
        self.assertEqual((verdict, words, coverage), ("valid_xml", 600, 1.0))
        self.assertTrue(payload.startswith(b"<?xml"))
        short = b"<response><title>Farming biodiversity outcomes</title><body>abstract only</body></response>"
        self.assertEqual(tdm.validate_xml(short, "Farming biodiversity outcomes", "10.1016/a", "elsevier")[0],
                         "no_full_text")

    def test_springer_selects_matching_doi(self):
        body = "result " * 600
        xml = ("<response><records><article><article-id>10.1007/wrong</article-id>"
               "<article-title>Wrong title</article-title><body>" + body + "</body></article>"
               "<article><article-id>10.1007/right</article-id>"
               "<article-title>Field biodiversity response</article-title><body>" + body +
               "</body></article></records></response>").encode()
        verdict, payload, _, coverage = tdm.validate_xml(xml, "Field biodiversity response", "10.1007/right", "springer")
        self.assertEqual((verdict, coverage), ("valid_xml", 1.0))
        self.assertNotIn(b"Wrong title", payload)

    def test_api_error_does_not_save_file_or_secret(self):
        row = {"openalex_id": "https://openalex.org/W1", "doi": "10.1016/a", "title": "Farming biodiversity"}
        with tempfile.TemporaryDirectory() as tmp:
            result = tdm.retrieve(row, "elsevier", {"key": "secret"}, Path(tmp),
                                  transport=lambda request: (403, "application/xml", b"denied"))
            self.assertEqual(result["status"], "api_error")
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertNotIn("secret", str(result))


if __name__ == "__main__":
    unittest.main()
