"""Convert one SYNERGY systematic review into a seed pack plus separate gold labels.

    python3 experiment/synergy_to_seed.py Brons_2024

Downloads the review's `labels.csv`, `metadata.json`, and OpenAlex `works_*.zip` files from the
asreview/synergy-dataset repository (cached under `.local/synergy-cache/`), then writes:

    .local/experiments/<review>-s<seed>/
      pack/seed.json     evidence workspace; starting criteria from --criteria, else the published criteria
      pack/studies.csv   development pool in shuffled pack order, with no labels
      gold/dev.csv       pack position, OpenAlex id, and label for each development study
      gold/heldout.csv   held-out studies with text and labels; never part of the pack
      manifest.json      source, label column, split, abstract sources, and counts of dropped records

OpenAlex has no abstract for many records, often because the publisher does not license it. For those
records the converter looks the DOI up in Semantic Scholar, then Europe PMC, then Crossref, and caches every
answer (including misses) in the review's cache folder, so later runs make no requests and stay
reproducible. Pass `--no-backfill` to skip this. Studies still without a title or abstract are dropped,
because the app requires both, and the manifest reports how many were dropped by label.

The split is stratified by label so the development and held-out pools keep the same inclusion rate. The gold
labels default to SYNERGY's title/abstract-stage column (`label_abstract_included`); pass `--label final`
for `label_included`, the decision after full-text review.
"""
import argparse
import csv
import html
import io
import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = "asreview/synergy-dataset"
DEFAULT_REF = "synergy_plus_v3.0"
LABEL_COLUMNS = {"abstract": "label_abstract_included", "final": "label_included"}
STUDY_COLUMNS = ["Title", "Authors", "Year", "Venue", "DOI", "Abstract"]
MAX_AUTHORS = 10
ROOT = Path(__file__).resolve().parent.parent


def fetch(url, data=None):
    headers = {"User-Agent": "screening-prototype-experiment"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


RETRY_CODES = {429, 500, 502, 503, 504}
LOOKUP_WORKERS = 4  # parallel DOI lookups in Europe PMC and Crossref; each request still pauses briefly
PENDING = object()


class Unavailable(Exception):
    """A source kept failing (rate limit, server error or timeout); the lookup should be tried again later."""


def fetch_json(url, data=None, tries=4, wait=5):
    """JSON, or None for a 404. Rate limits, server errors and timeouts are retried with backoff, then raise
    Unavailable so the caller can leave the lookup for a later run instead of recording a miss."""
    for attempt in range(tries):
        try:
            return json.loads(fetch(url, data))
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if error.code not in RETRY_CODES:
                raise
        except (TimeoutError, urllib.error.URLError, ConnectionError):
            pass
        if attempt < tries - 1:
            time.sleep(wait * (attempt + 1))
    raise Unavailable(url)


def clean_abstract(text):
    """Strip JATS/HTML tags and a leading 'Abstract' heading."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"^\s*(abstract|summary)[:.\s]+", "", text.strip(), flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def semantic_scholar(dois):
    """({doi: abstract}, set of DOIs whose batch could not be asked)."""
    found, unasked = {}, set()
    for start in range(0, len(dois), 400):
        batch = dois[start:start + 400]
        try:
            papers = fetch_json("https://api.semanticscholar.org/graph/v1/paper/batch?fields=abstract",
                                json.dumps({"ids": [f"DOI:{doi}" for doi in batch]}).encode()) or []
        except Unavailable:
            unasked.update(batch)
            continue
        for doi, paper in zip(batch, papers):
            if paper and paper.get("abstract"):
                found[doi] = clean_abstract(paper["abstract"])
    return found, unasked


def europe_pmc(doi):
    query = urllib.parse.quote(f'DOI:"{doi}"')
    result = fetch_json(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={query}&resultType=core&format=json") or {}
    hits = (result.get("resultList") or {}).get("result") or []
    hit = next((h for h in hits if (h.get("doi") or "").lower() == doi and h.get("abstractText")), None)
    return clean_abstract(hit["abstractText"]) if hit else None


def crossref(doi):
    message = (fetch_json(f"https://api.crossref.org/works/{urllib.parse.quote(doi)}") or {}).get("message") or {}
    return clean_abstract(message["abstract"]) if message.get("abstract") else None


def backfill(folder, dois):
    """Return {doi: {"abstract", "source"} or None}, asking each source only about DOIs still unanswered."""
    path = folder / "backfill.json"
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def save():
        path.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")

    pending = sorted({doi for doi in dois if doi not in cache})
    if pending:
        print(f"Looking up {len(pending)} missing abstracts by DOI…", file=sys.stderr)
        found, unasked = semantic_scholar(pending)
        for doi, abstract in found.items():
            cache[doi] = {"abstract": abstract, "source": "semantic_scholar"}
        save()
        def lookup_one(doi):
            """(doi, cache entry), or (doi, PENDING) when a source could not be asked."""
            complete = doi not in unasked  # a miss is final only if every source actually answered
            for source, lookup in (("europe_pmc", europe_pmc), ("crossref", crossref)):
                try:
                    abstract = lookup(doi)
                except Unavailable:
                    complete, abstract = False, None
                time.sleep(0.15)
                if abstract:
                    return doi, {"abstract": abstract, "source": source}
            return doi, (None if complete else PENDING)

        retry_later = 0
        todo = [doi for doi in pending if doi not in cache]
        with ThreadPoolExecutor(max_workers=LOOKUP_WORKERS) as pool:
            for number, (doi, entry) in enumerate(pool.map(lookup_one, todo), 1):
                if entry is PENDING:
                    retry_later += 1
                else:
                    cache[doi] = entry
                if number % 25 == 0:
                    save()
                    print(f"  {number}/{len(todo)} looked up", file=sys.stderr)
        save()
        if retry_later:
            print(f"  {retry_later} DOIs could not be checked against every source; rerun to try them again.",
                  file=sys.stderr)
    return {doi: cache.get(doi) for doi in dois}


def download(review, ref, cache):
    """Fetch the review's files once; later runs read the cache."""
    folder = cache / ref / review
    if (folder / "complete").exists():
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    try:
        listing = json.loads(fetch(f"https://api.github.com/repos/{REPO}/contents/{review}?ref={ref}"))
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{review}: not found in {REPO} at {ref} (HTTP {error.code}).") from None
    files = {item["name"]: item["download_url"] for item in listing if item["type"] == "file"}
    wanted = [n for n in sorted(files) if n in ("labels.csv", "metadata.json") or (n.startswith("works_") and n.endswith(".zip"))]
    if "labels.csv" not in wanted or not any(n.startswith("works_") for n in wanted):
        raise SystemExit(f"{review}: expected labels.csv and works_*.zip in the dataset folder.")
    for name in wanted:
        (folder / name).write_bytes(fetch(files[name]))
    (folder / "complete").write_text(ref)
    return folder


def abstract_text(work):
    """Rebuild an abstract from OpenAlex's inverted index, preferring SYNERGY's cleaned version."""
    index = work.get("abstract_inverted_index_cleaned") or work.get("abstract_inverted_index")
    if not index:
        return ""
    positions = [(position, word) for word, places in index.items() for position in places]
    return " ".join(word for _, word in sorted(positions)).strip()


def study_row(work):
    names = [(a.get("author") or {}).get("display_name") for a in work.get("authorships") or []]
    names = [n for n in names if n]
    authors = "; ".join(names[:MAX_AUTHORS]) + ("; et al." if len(names) > MAX_AUTHORS else "")
    source = (work.get("primary_location") or {}).get("source") or {}
    doi = (work.get("doi") or "").removeprefix("https://doi.org/")
    return {"Title": (work.get("display_name") or work.get("title") or "").strip(), "Authors": authors,
            "Year": str(work.get("publication_year") or ""), "Venue": source.get("display_name") or "",
            "DOI": doi, "Abstract": abstract_text(work)}


def load_review(folder, label_column, use_backfill=True, require_abstract=True):
    """Join OpenAlex works to labels; optionally keep titled records without abstracts for full-text work."""
    labels, both, unlabeled = {}, {}, 0
    with open(folder / "labels.csv", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get(label_column) not in ("0", "1"):
                unlabeled += 1  # some reviews leave the abstract-stage label blank for a few records
                continue
            key = row["openalex_id"].lower()
            labels[key] = int(row[label_column])
            both[key] = {name: (int(row[column]) if row.get(column) in ("0", "1") else "")
                         for name, column in LABEL_COLUMNS.items()}
    works = {}
    for archive in sorted(folder.glob("works_*.zip")):
        with zipfile.ZipFile(archive) as bundle:
            for name in sorted(bundle.namelist()):
                for work in json.loads(bundle.read(name)):
                    works[work["id"].lower()] = work
    rows = {openalex_id: study_row(works[openalex_id]) for openalex_id in labels if openalex_id in works}
    for row in rows.values():
        row["DOI"] = row["DOI"].lower()
    missing = [row["DOI"] for row in rows.values() if require_abstract and row["Title"] and not row["Abstract"] and row["DOI"]]
    found = backfill(folder, missing) if use_backfill and missing else {}
    kept, dropped = [], {"no_work": [0, 0], "no_title_or_abstract": [0, 0]}
    for openalex_id, label in labels.items():
        row = rows.get(openalex_id)
        if row is None:
            dropped["no_work"][label] += 1
            continue
        source = "openalex"
        if not row["Abstract"] and found.get(row["DOI"]):
            row["Abstract"], source = found[row["DOI"]]["abstract"], found[row["DOI"]]["source"]
        if not row["Title"] or (require_abstract and not row["Abstract"]):
            dropped["no_title_or_abstract"][label] += 1
            continue
        kept.append({"openalex_id": openalex_id, "label": label, "labels": both[openalex_id], "row": row,
                     "abstract_source": source})
    kept.sort(key=lambda s: s["openalex_id"])  # independent of file order, so the split depends only on the seed
    return kept, dropped, unlabeled


def split(studies, heldout_fraction, seed):
    """Stratified by label; both pools are then shuffled with the same seeded generator."""
    rng = random.Random(seed)
    dev, heldout = [], []
    for label in (0, 1):
        group = [s for s in studies if s["label"] == label]
        rng.shuffle(group)
        cut = round(len(group) * heldout_fraction)
        heldout += group[:cut]
        dev += group[cut:]
    rng.shuffle(dev)
    rng.shuffle(heldout)
    return dev, heldout


def published_criteria(folder):
    metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    return (metadata.get("publication") or {}).get("eligibility_criteria") or ""


def write_csv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(buffer.getvalue(), encoding="utf-8")


def build(review, folder, out, label, heldout_fraction, seed, criteria=None, ref=DEFAULT_REF, use_backfill=True,
          version_suffix=""):
    studies, dropped, unlabeled = load_review(folder, LABEL_COLUMNS[label], use_backfill)
    if not any(s["label"] for s in studies):
        raise SystemExit(f"{review}: no included studies remain after dropping records without abstracts.")
    dev, heldout = split(studies, heldout_fraction, seed)
    published = published_criteria(folder)
    if criteria is None:
        if not published:
            raise SystemExit(f"{review}: metadata.json has no eligibility criteria; pass --criteria.")
        criteria = [{"name": "Published eligibility criteria", "instruction": published, "weight": "medium"}]
    version = f"synergy-{review}-{label}-s{seed}"[:40 - len(version_suffix)] + version_suffix
    pack = out / "pack"
    pack.mkdir(parents=True, exist_ok=True)
    (pack / "seed.json").write_text(json.dumps({"version": version, "workspaces": [
        {"kind": "evidence", "name": f"{review} screening", "sources": "studies.csv", "criteria": criteria}]},
        indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_csv(pack / "studies.csv", STUDY_COLUMNS, [s["row"] for s in dev])
    # `label` is the column chosen with --label (it also stratifies the split); both stages are kept for scoring.
    gold = ["label", "abstract_label", "final_label", "abstract_source"]
    write_csv(out / "gold" / "dev.csv", ["position", "openalex_id", *gold],
              [{"position": i, "openalex_id": s["openalex_id"], "label": s["label"],
                "abstract_label": s["labels"]["abstract"], "final_label": s["labels"]["final"],
                "abstract_source": s["abstract_source"]} for i, s in enumerate(dev)])
    write_csv(out / "gold" / "heldout.csv", ["openalex_id", *gold, *STUDY_COLUMNS],
              [{"openalex_id": s["openalex_id"], "label": s["label"], "abstract_label": s["labels"]["abstract"],
                "final_label": s["labels"]["final"], "abstract_source": s["abstract_source"], **s["row"]}
               for s in heldout])

    def counts(pool):
        stages = {f"{name}_included": sum(1 for s in pool if s["labels"][name] == 1) for name in LABEL_COLUMNS}
        return {"studies": len(pool), "included": sum(s["label"] for s in pool), **stages}

    sources = {}
    for s in studies:
        sources.setdefault(s["abstract_source"], {"excluded": 0, "included": 0})["included" if s["label"] else "excluded"] += 1
    manifest = {"review": review, "repository": REPO, "ref": ref, "label": label,
                "label_column": LABEL_COLUMNS[label], "seed": seed, "heldout_fraction": heldout_fraction,
                "pack_version": version, "backfill": use_backfill, "dev": counts(dev), "heldout": counts(heldout),
                "abstract_sources": dict(sorted(sources.items())),
                "dropped": {"no_label": unlabeled,
                            **{reason: {"excluded": n[0], "included": n[1]} for reason, n in dropped.items()}},
                "published_criteria": published}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review", help="SYNERGY dataset folder name, e.g. Brons_2024")
    parser.add_argument("--ref", default=DEFAULT_REF, help=f"repository tag or branch (default {DEFAULT_REF})")
    parser.add_argument("--label", choices=LABEL_COLUMNS, default="abstract",
                        help="gold label: title/abstract stage (default) or final full-text decision")
    parser.add_argument("--heldout", type=float, default=0.3, help="held-out fraction per label (default 0.3)")
    parser.add_argument("--seed", type=int, default=0, help="split and order seed (default 0)")
    parser.add_argument("--criteria", type=Path, help="JSON list of {name, instruction, weight} starting criteria")
    parser.add_argument("--out", type=Path, help="output directory (default .local/experiments/<review>-s<seed>)")
    parser.add_argument("--cache", type=Path, default=ROOT / ".local" / "synergy-cache")
    parser.add_argument("--no-backfill", action="store_true", help="do not look up missing abstracts by DOI")
    args = parser.parse_args(argv)
    if not 0 < args.heldout < 1:
        parser.error("--heldout must be between 0 and 1.")
    criteria = json.loads(args.criteria.read_text(encoding="utf-8")) if args.criteria else None
    out = args.out or ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}"
    if (out / "manifest.json").exists():
        raise SystemExit(f"{out} already exists; choose another --out or --seed.")
    folder = download(args.review, args.ref, args.cache)
    manifest = build(args.review, folder, out, args.label, args.heldout, args.seed, criteria, args.ref,
                     not args.no_backfill)
    lost = manifest["dropped"]
    missing = {key: lost["no_work"][key] + lost["no_title_or_abstract"][key] for key in ("excluded", "included")}
    filled = {key: sum(n[key] for source, n in manifest["abstract_sources"].items() if source != "openalex")
              for key in ("excluded", "included")}
    print(f"{out}\n  development: {manifest['dev']['studies']} studies, {manifest['dev']['included']} included"
          f"\n  held out:    {manifest['heldout']['studies']} studies, {manifest['heldout']['included']} included"
          f"\n  backfilled:  {filled['included']} included and {filled['excluded']} excluded abstracts by DOI"
          f"\n  dropped:     {missing['included']} included and {missing['excluded']} excluded records without"
          f" a title or abstract; {lost['no_label']} without a label")
    return 0


if __name__ == "__main__":
    sys.exit(main())
