"""Offline checks for full-text extraction and coverage flags."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fulltext_extract", HERE / "fulltext_extract.py")
extractor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extractor)


class ExtractionTests(unittest.TestCase):
    def test_xml_uses_body_and_flags_short_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "W1.xml"
            path.write_text("<article><front><article-title>Farming and biodiversity</article-title></front>"
                            "<body><p>Short body text.</p></body><back><ref-list>References omitted.</ref-list></back>"
                            "</article>")
            text, words, pages, coverage, flags = extractor.extract(path, "Farming and biodiversity")
            self.assertEqual((text, words, pages, coverage), ("Short body text.", 3, 0, 1.0))
            self.assertEqual(flags, ["low_text"])

    def test_audit_reports_missing_and_unrelated_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            files = base / "files"
            files.mkdir()
            (files / "W1.xml").write_text("<article><front><article-title>Another paper</article-title></front>"
                                          "<body><p>Text.</p></body></article>")
            rows = [{"set": "heldout", "final_label": "1", "openalex_id": "https://openalex.org/W1",
                     "title": "Farming and biodiversity"},
                    {"set": "dev", "final_label": "0", "openalex_id": "https://openalex.org/W2", "title": "Missing"}]
            results = extractor.audit(rows, files, base / "text")
            self.assertEqual([r["status"] for r in results], ["review", "missing"])
            self.assertIn("title_mismatch", results[0]["flags"])
            self.assertTrue((base / "text/W1.txt").exists())

    def test_elsevier_style_sections_and_title_are_extracted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "W3.xml"
            path.write_text('<article xmlns:ce="urn:ce"><ce:title>Farming and biodiversity</ce:title>'
                            '<ce:sections><ce:p>Methods measured species.</ce:p><ce:p>Results were positive.</ce:p>'
                            '</ce:sections></article>')
            text, words, _, coverage, flags = extractor.extract(path, "Farming and biodiversity")
            self.assertEqual(text, "Methods measured species.\n\nResults were positive.")
            self.assertEqual((words, coverage, flags), (6, 1.0, ["low_text"]))


if __name__ == "__main__":
    unittest.main()
