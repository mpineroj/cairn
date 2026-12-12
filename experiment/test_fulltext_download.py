"""Offline tests for fulltext_download.py: a stubbed fetcher, no network."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fulltext_download", HERE / "fulltext_download.py")
dl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dl)


def row(i, ctype="application/pdf", status="200"):
    return {"set": "heldout", "final_label": "1", "openalex_id": f"https://openalex.org/w{i}", "doi": f"10.1/{i}",
            "best_source": "openalex", "best_url": f"https://x/{i}", "head_status": status, "content_type": ctype}


class DownloadTests(unittest.TestCase):
    def test_keeps_real_files_rejects_disguised_pages_and_skips_unwanted_rows(self):
        bodies = {"https://x/1": b"%PDF-1.7 ...", "https://x/2": b"<!doctype html><title>Sign in</title>",
                  "https://x/3": b'<?xml version="1.0"?><article/>'}

        def fetcher(url):
            if url == "https://x/4":
                raise TimeoutError()
            return bodies[url]

        folder = Path(tempfile.mkdtemp()) / "files"
        rows = [row(1), row(2), row(3, "application/xml"), row(4), row(5, "text/html"), row(6, status="403")]
        results = dl.download(rows, folder, fetcher=fetcher, pause=0)
        status = {r["openalex_id"][-2:]: r["status"] for r in results}
        self.assertEqual(status, {"w1": "downloaded", "w2": "rejected: not a PDF or XML file", "w3": "downloaded",
                                  "w4": "failed: TimeoutError"})
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["W1.pdf", "W3.xml"])

    def test_rerun_keeps_existing_files_without_fetching(self):
        folder = Path(tempfile.mkdtemp()) / "files"
        dl.download([row(1)], folder, fetcher=lambda url: b"%PDF-1.4", pause=0)
        results = dl.download([row(1)], folder, fetcher=lambda url: self.fail("fetched again"), pause=0)
        self.assertEqual(results[0]["status"], "kept")

    def test_kind_detection(self):
        self.assertEqual(dl.kind_of(b"  %PDF-1.5"), "pdf")
        self.assertEqual(dl.kind_of(b"<article xmlns='x'>"), "xml")
        self.assertIsNone(dl.kind_of(b"<html>"))


if __name__ == "__main__":
    unittest.main()
