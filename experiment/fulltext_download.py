"""Download the free full texts listed in a full-text manifest, keeping only files that really are PDF or XML.

    python3 experiment/fulltext_download.py Cozim-Melges_2024

Reads `fulltext/manifest.csv` (written by fulltext_manifest.py) and downloads each paper whose preferred link
answered the HEAD check with a PDF or XML content type. Files go to `fulltext/files/<openalex id>.pdf|.xml`.
A file is kept only if its first bytes match its type (`%PDF-` for PDF, an XML declaration or `<article` for XML)
and it is under 50 MB; anything else (a login or paywall page served as PDF, for instance) is discarded.
Downloaded files are only stored, never opened or executed here. Existing files are skipped, so reruns resume.
Results are recorded in `fulltext/downloads.csv`.
"""
import argparse
import csv
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MAX_BYTES = 50 * 1024 * 1024
FILE_TYPES = {"application/pdf": "pdf", "application/octet-stream": "pdf", "application/xml": "xml", "text/xml": "xml"}


def wanted(row):
    return str(row["head_status"]) == "200" and row["content_type"].split(";")[0].strip() in FILE_TYPES


def kind_of(data):
    """'pdf', 'xml' or None, from the first bytes of a file."""
    head = data[:1024].lstrip()
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"<?xml") or head.startswith(b"<article") or head.startswith(b"<!DOCTYPE article"):
        return "xml"
    return None


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "screening-prototype-experiment"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("larger than 50 MB")
    return data


def safe_name(openalex_id):
    return openalex_id.rstrip("/").rsplit("/", 1)[-1].upper()


def download(rows, folder, fetcher=fetch, pause=1.0):
    folder.mkdir(parents=True, exist_ok=True)
    results = []
    for row in rows:
        if not wanted(row):
            continue
        name = safe_name(row["openalex_id"])
        existing = sorted(folder.glob(f"{name}.*"))
        if existing:
            results.append({**base(row), "status": "kept", "file": existing[0].name, "bytes": existing[0].stat().st_size})
            continue
        try:
            data = fetcher(row["best_url"])
            kind = kind_of(data)
            if kind is None:
                results.append({**base(row), "status": "rejected: not a PDF or XML file", "file": "", "bytes": len(data)})
            else:
                path = folder / f"{name}.{kind}"
                path.write_bytes(data)
                results.append({**base(row), "status": "downloaded", "file": path.name, "bytes": len(data)})
        except Exception as error:  # recorded per file; the next file still runs
            results.append({**base(row), "status": f"failed: {type(error).__name__}", "file": "", "bytes": ""})
        time.sleep(pause)
    return results


def base(row):
    return {k: row[k] for k in ("set", "final_label", "openalex_id", "doi", "best_source", "best_url")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    out = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}" / "fulltext"
    rows = list(csv.DictReader(open(out / "manifest.csv", newline="", encoding="utf-8")))
    results = download(rows, out / "files")
    columns = ["set", "final_label", "openalex_id", "doi", "best_source", "best_url", "status", "file", "bytes"]
    with open(out / "downloads.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, columns)
        writer.writeheader()
        writer.writerows(results)
    ok = [r for r in results if r["status"] in ("downloaded", "kept")]
    print(f"{out / 'files'}\n  {len(ok)} of {len(results)} files saved"
          f" ({sum(int(r['bytes']) for r in ok) / 1e6:.1f} MB); {len(results) - len(ok)} rejected or failed")
    for r in results:
        if r not in ok:
            print(f"  {r['status']}: {r['best_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
