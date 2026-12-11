"""Extract and audit the full texts already saved for one experiment split.

    cd backend && uv run python ../experiment/fulltext_extract.py Cozim-Melges_2024

Writes per-paper .txt files and fulltext/extraction.csv. Flags need review; this
script does not discard source files or decide which papers enter the experiment.
"""

import argparse
import csv
import io
import logging
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from pypdf import PdfReader

from fulltext_recover import title_coverage

ROOT = Path(__file__).resolve().parent.parent
logging.getLogger("pypdf").setLevel(logging.ERROR)
COLUMNS = ("set", "final_label", "openalex_id", "title", "file", "kind", "status", "flags",
           "words", "pages", "title_coverage", "text_file", "error")


def normalize_text(text):
    return "\n\n".join(" ".join(block.split()) for block in re.split(r"\n\s*\n", text) if block.strip())


def xml_body(root):
    """Use article body content, excluding front matter and references."""
    body = next((element for element in root.iter() if element.tag.rsplit("}", 1)[-1] in ("body", "sections")), None)
    if body is None:
        return ""
    paragraphs = [normalize_text(" ".join(element.itertext())) for element in body.iter()
                  if element.tag.rsplit("}", 1)[-1] == "p"]
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph) or normalize_text(" ".join(body.itertext()))


def xml_title_coverage(root, expected):
    titles = [normalize_text(" ".join(element.itertext())) for element in root.iter()
              if element.tag.rsplit("}", 1)[-1] in ("article-title", "title")]
    return max((title_overlap(expected, candidate) for candidate in titles), default=0.0)


def title_overlap(expected, actual):
    words = lambda value: set(re.findall(r"[a-z]{4,}", value.lower()))
    a = words(expected)
    return round(len(a & words(actual)) / len(a), 3) if a else 0.0


def extract(path, title):
    data = path.read_bytes()
    if path.suffix.lower() == ".pdf":
        reader = PdfReader(io.BytesIO(data), strict=False)
        pages = len(reader.pages)
        text = normalize_text("\n\n".join(page.extract_text() or "" for page in reader.pages))
        coverage = title_coverage(title, reader)
    elif path.suffix.lower() == ".xml":
        root = ET.fromstring(data)
        pages = 0
        text = xml_body(root)
        coverage = xml_title_coverage(root, title)
    else:
        raise ValueError(f"unsupported file type: {path.suffix}")
    words = len(text.split())
    flags = []
    if coverage < 0.6:
        flags.append("title_mismatch")
    if words < 500:
        flags.append("low_text")
    if not text:
        flags.append("empty_text")
    return text, words, pages, coverage, flags


def audit(manifest_rows, files, text_folder):
    text_folder.mkdir(parents=True, exist_ok=True)
    results = []
    for row in manifest_rows:
        name = row["openalex_id"].rsplit("/", 1)[-1].upper()
        found = sorted(files.glob(f"{name}.*"))
        result = {key: row[key] for key in ("set", "final_label", "openalex_id", "title")}
        result.update(file="", kind="", status="missing", flags="", words="", pages="",
                      title_coverage="", text_file="", error="")
        if found:
            path = found[0]
            result.update(file=path.name, kind=path.suffix.lower().lstrip("."))
            try:
                text, words, pages, coverage, flags = extract(path, row["title"])
                target = text_folder / f"{name}.txt"
                target.write_text(text + "\n", encoding="utf-8")
                result.update(status="review" if flags else "ok", flags=";".join(flags), words=words,
                              pages=pages, title_coverage=coverage, text_file=target.name)
            except Exception as error:
                result.update(status="error", error=f"{type(error).__name__}: {str(error)[:180]}")
        results.append(result)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}" / "fulltext"
    with (base / "manifest.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    results = audit(rows, base / "files", base / "text")
    with (base / "extraction.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(results)
    counts = {status: sum(r["status"] == status for r in results) for status in ("ok", "review", "error", "missing")}
    print(f"{base / 'extraction.csv'}: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
