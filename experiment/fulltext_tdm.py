"""Retrieve missing papers through publisher-approved text and data mining APIs.

    cd backend && uv run python ../experiment/fulltext_tdm.py Cozim-Melges_2024 --dry-run
    cd backend && uv run python ../experiment/fulltext_tdm.py Cozim-Melges_2024 --provider wiley

Credentials are read from environment variables or owner-local .local files.
Requests are sequential, logged without credentials, and saved only when content
parses, contains full text, and matches the expected study title.
"""

import argparse
import csv
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from fulltext_recover import verify_pdf, write_remaining

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 50 * 1024 * 1024
logging.getLogger("pypdf").setLevel(logging.ERROR)


def provider_for(doi):
    doi = doi.lower()
    if doi.startswith("10.1016/"):
        return "elsevier"
    if doi.startswith(("10.1002/", "10.1111/")):
        return "wiley"
    if doi.startswith(("10.1007/", "10.1038/")):
        return "springer"
    return ""


def credential(env, filename):
    value = os.environ.get(env, "").strip()
    path = ROOT / ".local" / filename
    return value or (path.read_text(encoding="utf-8").strip() if path.exists() else "")


def credentials(provider):
    if provider == "elsevier":
        key = credential("ELSEVIER_API_KEY", "elsevier-api-key")
        if not key:
            raise ValueError("Elsevier API key missing: set ELSEVIER_API_KEY or .local/elsevier-api-key")
        return {"key": key, "insttoken": credential("ELSEVIER_INSTTOKEN", "elsevier-insttoken")}
    if provider == "wiley":
        token = credential("WILEY_TDM_TOKEN", "wiley-tdm-token")
        if not token:
            raise ValueError("Wiley TDM token missing: set WILEY_TDM_TOKEN or .local/wiley-tdm-token")
        return {"token": token}
    key = credential("SPRINGER_TDM_API_KEY", "springer-tdm-api-key")
    metric = credential("SPRINGER_TDM_API_METRIC", "springer-tdm-api-metric")
    if not key or not metric:
        raise ValueError("Springer full-text API key and metric missing: set SPRINGER_TDM_API_KEY and SPRINGER_TDM_API_METRIC or their .local files")
    return {"key": key, "metric": metric}


def request_for(provider, doi, secrets):
    quoted = urllib.parse.quote(doi, safe="/")
    if provider == "elsevier":
        url = f"https://api.elsevier.com/content/article/doi/{quoted}?view=FULL"
        headers = {"X-ELS-APIKey": secrets["key"], "Accept": "text/xml"}
        if secrets.get("insttoken"):
            headers["X-ELS-Insttoken"] = secrets["insttoken"]
        return urllib.request.Request(url, headers=headers)
    if provider == "wiley":
        url = f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{quoted}"
        return urllib.request.Request(url, headers={"Wiley-TDM-Client-Token": secrets["token"], "Accept": "application/pdf"})
    query = urllib.parse.urlencode({"q": f"doi:{doi}", "api_key": f"{secrets['key']}/{secrets['metric']}"})
    return urllib.request.Request(f"https://api.springernature.com/xmldata/jats?{query}",
                                  headers={"Accept": "application/xml"})


def fetch(request, timeout=60):
    """Read a bounded API response; caller logs no request URL or credentials."""
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", ""), b""
    with response:
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("response exceeds 50 MB")
        return response.status, response.headers.get("Content-Type", ""), data


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def title_overlap(expected, actual):
    from fulltext_extract import title_overlap as overlap
    return overlap(expected, actual)


def validate_xml(data, title, doi, provider):
    """Return XML containing one full article, or a reason to reject it."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return "invalid_xml", b"", 0, 0.0
    if provider == "springer":
        articles = [element for element in root.iter() if local_name(element.tag) == "article"]
        def has_doi(article):
            return any((element.text or "").strip().lower() == doi.lower()
                       for element in article.iter() if local_name(element.tag) == "article-id")
        root = next((article for article in articles if has_doi(article)), None)
        if root is None:
            return "doi_mismatch", b"", 0, 0.0
    sections = next((element for element in root.iter() if local_name(element.tag) in ("body", "sections")), None)
    body_text = " ".join(sections.itertext()) if sections is not None else ""
    words = len(body_text.split())
    titles = [" ".join(element.itertext()) for element in root.iter()
              if local_name(element.tag) in ("article-title", "title")]
    coverage = max((title_overlap(title, candidate) for candidate in titles), default=0.0)
    if words < 500:
        return "no_full_text", b"", words, coverage
    if coverage < 0.6:
        return "title_mismatch", b"", words, coverage
    return "valid_xml", ET.tostring(root, encoding="utf-8", xml_declaration=True), words, coverage


def validate_pdf(data, title):
    return verify_pdf(data, title)


def retrieve(row, provider, secrets, folder, *, transport=fetch):
    name = row["openalex_id"].rsplit("/", 1)[-1].upper()
    result = {"openalex_id": row["openalex_id"], "doi": row["doi"], "provider": provider,
              "status": "missing", "file": "", "http_status": "", "detail": ""}
    if list(folder.glob(name + ".*")):
        result["status"] = "kept"
        return result
    try:
        status, content_type, data = transport(request_for(provider, row["doi"], secrets))
        result["http_status"] = status
        if status != 200:
            result["status"] = "api_error"
            return result
        if provider == "wiley":
            verdict, pages, coverage = validate_pdf(data, row["title"])
            result["detail"] = f"{verdict};pages={pages};title_coverage={coverage}"
            if verdict != "valid_pdf":
                result["status"] = "rejected"
                return result
            extension = "pdf"
            payload = data
        else:
            verdict, payload, words, coverage = validate_xml(data, row["title"], row["doi"], provider)
            result["detail"] = f"{verdict};words={words};title_coverage={coverage}"
            if verdict != "valid_xml":
                result["status"] = "rejected"
                return result
            extension = "xml"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.{extension}"
        path.write_bytes(payload)
        result.update(status="retrieved", file=path.name, bytes=len(payload))
    except Exception as error:
        result.update(status="error", detail=type(error).__name__)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--provider", choices=("elsevier", "wiley", "springer"), help="Only use this publisher's API")
    parser.add_argument("--dry-run", action="store_true", help="Count eligible missing papers without credentials or requests")
    parser.add_argument("--limit", type=int, help="Try only the first N papers per provider")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}" / "fulltext"
    with (base / "manifest.csv").open(newline="", encoding="utf-8") as handle:
        all_rows = list(csv.DictReader(handle))
    folder = base / "files"
    groups = {provider: [] for provider in ("elsevier", "wiley", "springer")}
    for row in all_rows:
        name = row["openalex_id"].rsplit("/", 1)[-1].upper()
        provider = provider_for(row.get("doi", ""))
        if provider and not list(folder.glob(name + ".*")):
            groups[provider].append(row)
    print("Missing API candidates:", ", ".join(f"{provider}={len(rows)}" for provider, rows in groups.items()))
    if args.dry_run:
        return 0
    providers = [args.provider] if args.provider else list(groups)
    secrets = {provider: credentials(provider) for provider in providers if groups[provider]}
    log_path = base / "tdm_results.jsonl"
    with log_path.open("a", encoding="utf-8") as log:
        for provider in providers:
            rows = groups[provider][:args.limit] if args.limit else groups[provider]
            for index, row in enumerate(rows, 1):
                result = retrieve(row, provider, secrets[provider], folder)
                log.write(json.dumps(result, ensure_ascii=False) + "\n")
                log.flush()
                print(f"{provider} [{index}/{len(rows)}] {result['status']} {row['openalex_id'].rsplit('/', 1)[-1]}", flush=True)
                if provider == "wiley" and index < len(rows):
                    time.sleep(10)  # Wiley: at most 60 requests per 10 minutes.
                elif provider != "wiley" and index < len(rows):
                    time.sleep(1)
    remaining = write_remaining(all_rows, folder, base)
    print(f"{remaining} papers remain; API results: {log_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
