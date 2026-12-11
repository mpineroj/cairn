"""Try public HTTP links and landing pages for papers still missing full text.

    cd backend && uv run python ../experiment/fulltext_recover.py Cozim-Melges_2024

Uses the existing full-text manifest and cached SYNERGY/OpenAlex works. It sends no
cookies or credentials, uses no browser, and accepts only PDFs whose first pages
match the expected paper title. Run details go to fulltext/recovery_results.jsonl.
"""

import argparse
import csv
import io
import json
import logging
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 50 * 1024 * 1024
MAX_HTML_BYTES = 1_000_000
USER_AGENT = "screening-prototype-experiment"
PDF_HINTS = (".pdf", "/pdf/", "/epdf/", "downloadpdf", "viewcontent.cgi", "/bitstreams/")


def valid_url(url):
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.hostname) and parsed.hostname not in ("localhost", "127.0.0.1")


def supplementary_pdf_url(url):
    path = urllib.parse.unquote(urllib.parse.urlparse(url).path).lower()
    return "/esm/" in path or "_moesm" in path or "supplementary" in path or "supplemental" in path


def candidates(row, work, source_cache):
    """Known PDF links first, then landing pages and DOI; preserve order."""
    found = []
    if row.get("best_url"):
        found.append((row["best_url"], row.get("best_source") or "manifest"))
    locations = [work.get("best_oa_location") or {}, work.get("primary_location") or {}] + (work.get("locations") or [])
    for location in locations:
        if location.get("pdf_url"):
            found.append((location["pdf_url"], "openalex_pdf"))
    doi = row.get("doi", "").lower()
    if source_cache.get(f"s2:{doi}"):
        found.append((source_cache[f"s2:{doi}"], "semantic_scholar"))
    if (work.get("open_access") or {}).get("oa_url"):
        found.append((work["open_access"]["oa_url"], "openalex_oa"))
    for location in locations:
        if location.get("landing_page_url"):
            found.append((location["landing_page_url"], "openalex_landing"))
    if doi:
        found.append((f"https://doi.org/{doi}", "doi"))
    seen = set()
    return [(url, source) for url, source in found if valid_url(url) and not (url in seen or seen.add(url))]


class PdfLinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and (attrs.get("name", "").lower() in ("citation_pdf_url", "wkhealth_pdf_url")
                              or attrs.get("property", "").lower() == "og:pdf"):
            self.links.append(attrs.get("content", ""))
        elif tag in ("iframe", "embed", "object"):
            self.links.append(attrs.get("src") or attrs.get("data") or "")
        elif tag == "a":
            self.anchor = (attrs.get("href", ""), " ".join(str(attrs.get(k, "")) for k in ("title", "aria-label", "type")))

    def handle_data(self, data):
        if self.anchor:
            url, label = self.anchor
            self.anchor = (url, label + " " + data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            url, label = self.anchor
            haystack = (url + " " + label).lower()
            if any(hint in haystack for hint in PDF_HINTS) or "download pdf" in haystack or label.strip().lower() == "pdf":
                self.links.append(url)
            self.anchor = None


def html_pdf_links(data, base_url):
    parser = PdfLinkParser()
    parser.feed(data.decode("utf-8", errors="ignore"))
    seen = set()
    links = []
    for raw in parser.links:
        url = urllib.parse.urljoin(base_url, raw)
        if valid_url(url) and url not in seen:
            seen.add(url)
            links.append(url)
    return links


def get(url, timeout):
    """Return status, final URL, content type, and a bounded response body."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        return error.code, error.url, error.headers.get("Content-Type", ""), b""
    with response:
        content_type = response.headers.get("Content-Type", "")
        limit = MAX_HTML_BYTES if "html" in content_type.lower() else MAX_BYTES
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError(f"response exceeds {limit} bytes")
        return response.status, response.url, content_type, data


def title_coverage(title, reader):
    words = lambda value: set(re.findall(r"[a-z]{4,}", unicodedata.normalize("NFKD", value).lower()))
    expected = words(title)
    text = " ".join(reader.pages[i].extract_text() or "" for i in range(min(2, len(reader.pages))))
    return round(len(expected & words(text)) / len(expected), 3) if expected else 0.0


def verify_pdf(data, title):
    if not data.lstrip().startswith(b"%PDF-"):
        return "not_pdf", 0, 0.0
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        pages = len(reader.pages)
        coverage = title_coverage(title, reader) if pages else 0.0
        if not pages or coverage < 0.6:
            return "title_mismatch", pages, coverage
        words = sum(len((page.extract_text() or "").split()) for page in reader.pages)
        return ("valid_pdf" if words >= 500 else "low_text"), pages, coverage
    except Exception:
        return "invalid_pdf", 0, 0.0


def recover(row, work, source_cache, folder, *, request=get, verifier=verify_pdf, max_requests=7, timeout=10):
    """Find one verified PDF. Return a serializable trace for the paper."""
    name = row["openalex_id"].rstrip("/").rsplit("/", 1)[-1].upper()
    existing = sorted(folder.glob(f"{name}.*"))
    result = {"openalex_id": row["openalex_id"], "title": row.get("title", ""), "set": row.get("set", ""),
              "final_label": row.get("final_label", ""), "status": "missing", "file": "", "attempts": []}
    if existing:
        result.update(status="kept", file=existing[0].name)
        return result
    queue = candidates(row, work, source_cache)
    seen = set()
    while queue and len(result["attempts"]) < max_requests:
        url, source = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        attempt = {"source": source, "url": url}
        if supplementary_pdf_url(url):
            attempt["result"] = "supplementary_link"
            result["attempts"].append(attempt)
            continue
        try:
            status, final_url, content_type, data = request(url, timeout)
            attempt.update(http_status=status, final_url=final_url, content_type=content_type)
            if not 200 <= status < 300:
                attempt["result"] = "http_error"
            elif data.lstrip().startswith(b"%PDF-"):
                verdict, pages, coverage = verifier(data, row.get("title", ""))
                attempt.update(result=verdict, pages=pages, title_coverage=coverage, bytes=len(data))
                if verdict == "valid_pdf":
                    folder.mkdir(parents=True, exist_ok=True)
                    target = folder / f"{name}.pdf"
                    target.write_bytes(data)
                    result.update(status="recovered", file=target.name, bytes=len(data), source=source)
            elif "html" in content_type.lower() or data.lstrip().lower().startswith((b"<!doctype html", b"<html")):
                links = html_pdf_links(data[:MAX_HTML_BYTES], final_url)
                queue.extend((link, "html_link") for link in links)
                attempt.update(result="html", links_found=len(links))
            else:
                attempt["result"] = "not_pdf"
        except Exception as error:
            attempt.update(result="error", error=f"{type(error).__name__}: {str(error)[:160]}")
        result["attempts"].append(attempt)
        if result["status"] == "recovered":
            break
    return result


def load_works(cache_folder, ids):
    works = {}
    for archive in sorted(cache_folder.glob("works_*.zip")):
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                for work in json.loads(bundle.read(name)):
                    if work["id"].lower() in ids:
                        works[work["id"].lower()] = work
    return works


def write_remaining(rows, files, base):
    """Refresh library handoff lists from the actual files on disk."""
    missing = []
    for row in rows:
        name = row["openalex_id"].rsplit("/", 1)[-1].upper()
        if not list(files.glob(name + ".*")):
            missing.append({key: row[key] for key in ("set", "final_label", "doi", "title", "openalex_id")})
    with (base / "needs_library_remaining.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=("set", "final_label", "doi", "title", "openalex_id"))
        writer.writeheader()
        writer.writerows(missing)
    (base / "needs_library_remaining_dois.txt").write_text(
        "".join(row["doi"] + "\n" for row in missing if row["doi"]), encoding="utf-8")
    return len(missing)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--limit", type=int, help="Only try the first N missing papers")
    parser.add_argument("--ids", nargs="*", help="Only try these OpenAlex IDs (e.g. W123)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-requests", type=int, default=7)
    parser.add_argument("--timeout", type=int, default=10)
    args = parser.parse_args(argv)
    if args.workers < 1 or args.max_requests < 1 or args.timeout < 1 or (args.limit is not None and args.limit < 1):
        parser.error("workers, max-requests, timeout and limit must be positive")
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}" / "fulltext"
    all_rows = list(csv.DictReader((base / "manifest.csv").open(newline="", encoding="utf-8")))
    rows = all_rows
    ids = {value.rsplit("/", 1)[-1].lower() for value in args.ids or []}
    if ids:
        rows = [row for row in rows if row["openalex_id"].rsplit("/", 1)[-1].lower() in ids]
    files = base / "files"
    rows = [row for row in rows if not list(files.glob(row["openalex_id"].rsplit("/", 1)[-1].upper() + ".*"))]
    if args.limit:
        rows = rows[:args.limit]
    cache_folder = ROOT / ".local" / "synergy-cache" / "synergy_plus_v3.0" / args.review
    works = load_works(cache_folder, {row["openalex_id"].lower() for row in rows})
    source_path = cache_folder / "fulltext_sources.json"
    source_cache = json.loads(source_path.read_text()) if source_path.exists() else {}
    trace_path = base / "recovery_results.jsonl"
    recovered = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool, trace_path.open("a", encoding="utf-8") as trace:
        futures = {pool.submit(recover, row, works.get(row["openalex_id"].lower(), {}), source_cache, files,
                               max_requests=args.max_requests, timeout=args.timeout): row for row in rows}
        for index, future in enumerate(as_completed(futures), 1):
            result = future.result()
            recovered += result["status"] == "recovered"
            trace.write(json.dumps(result, ensure_ascii=False) + "\n")
            trace.flush()
            print(f"[{index}/{len(rows)}] {result['status']:<9} {result['openalex_id'].rsplit('/', 1)[-1]}", flush=True)
    remaining = write_remaining(all_rows, files, base)
    print(f"Recovered {recovered} verified PDFs from {len(rows)} attempted papers; {remaining} remain. Trace: {trace_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
