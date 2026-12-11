"""Pick the papers a full-text version of the experiment needs and find free copies of them. Downloads nothing.

    python3 experiment/fulltext_manifest.py Cozim-Melges_2024

Selection comes first and ignores abstracts and availability, so the sample is not biased toward
abstract or open-access coverage. It splits all titled, final-labeled review records by final label:
  held-out   every final include plus other studies up to --heldout papers (seeded draw)
  dev        --dev studies from the development pool, stratified by final label (seeded draw)

For each selected paper the script lists free full-text sources, in order of preference:
  europe_pmc   Europe PMC full-text XML for open-access PMC articles (clean text, no PDF parsing)
  openalex     PDF links in the paper's OpenAlex locations
  semantic_scholar   Semantic Scholar's openAccessPdf link
and checks the preferred link with one HEAD request (status, content type, size), unless --skip-head is set.
Lookups are cached in the
review's cache folder. Unpaywall is not used because it requires an email address on every request.

Writes `.local/experiments/<review>-s<seed>/fulltext/manifest.csv` (one row per paper) and `manifest.json`
(selection, counts by set and source, total size of what is reachable).
"""
import argparse
import csv
import importlib.util
import json
import random
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
spec = importlib.util.spec_from_file_location("synergy_to_seed", HERE / "synergy_to_seed.py")
converter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(converter)

COLUMNS = ["set", "openalex_id", "doi", "title", "final_label", "sources", "best_source", "best_url",
           "head_status", "content_type", "size_bytes"]
SELECTION_COLUMNS = ["set", "openalex_id", "label", "abstract_label", "final_label", "abstract_source",
                     *converter.STUDY_COLUMNS]


def select(heldout, dev, heldout_n, dev_n, review, seed):
    """(held-out selection, dev selection); each a list of rows from the gold files, in a seeded order."""
    rng = random.Random(f"{review}:fulltext:{seed}")
    is_final = lambda row: str(row.get("final_label", row.get("label"))) == "1"
    finals = [r for r in heldout if is_final(r)]
    rest = [r for r in heldout if not is_final(r)]
    if len(finals) > heldout_n:
        raise ValueError(f"Held-out size {heldout_n} would drop {len(finals) - heldout_n} final includes.")
    held = finals + rng.sample(rest, min(heldout_n - len(finals), len(rest)))
    dev_finals = [r for r in dev if is_final(r)]
    dev_rest = [r for r in dev if not is_final(r)]
    n_final = round(dev_n * len(dev_finals) / len(dev)) if dev else 0
    chosen = rng.sample(dev_finals, min(n_final, len(dev_finals))) + rng.sample(dev_rest, min(dev_n - n_final, len(dev_rest)))
    return held, chosen


def selection(review, folder, heldout_n, dev_n, seed):
    """Select from the original final-labeled review, including papers with no abstract."""
    studies, dropped, unlabeled = converter.load_review(
        folder, converter.LABEL_COLUMNS["final"], use_backfill=False, require_abstract=False)
    dev, heldout = converter.split(studies, 0.3, seed)
    held, dev_sel = select(heldout, dev, heldout_n, dev_n, review, seed)
    def flatten(split, item):
        return {"set": split, "openalex_id": item["openalex_id"], "label": item["label"],
                "abstract_label": item["labels"]["abstract"], "final_label": item["labels"]["final"],
                "abstract_source": item["abstract_source"] if item["row"]["Abstract"] else "",
                **item["row"]}
    rows = [flatten("heldout", item) for item in held] + [flatten("dev", item) for item in dev_sel]
    population = {"labeled": len(studies) + sum(dropped["no_work"]) + sum(dropped["no_title_or_abstract"]),
                  "titled": len(studies), "final_includes": sum(item["label"] for item in studies),
                  "missing_abstract": sum(not item["row"]["Abstract"] for item in studies),
                  "dropped_no_work": sum(dropped["no_work"]),
                  "dropped_no_title": sum(dropped["no_title_or_abstract"]), "unlabeled": unlabeled,
                  "split": {"heldout": len(heldout), "dev": len(dev)}}
    return rows, population


def openalex_pdfs(work):
    seen, urls = set(), []
    for location in [work.get("best_oa_location")] + (work.get("locations") or []):
        url = (location or {}).get("pdf_url")
        if url and url not in seen:
            seen.add(url)
            urls.append(url)
    return urls


def cached(cache, key, lookup):
    if key not in cache:
        try:
            cache[key] = lookup()
        except converter.Unavailable:
            return None  # not cached, so a later run asks again
    return cache[key]


def europe_pmc_xml(doi):
    query = urllib.parse.quote(f'DOI:"{doi}"')
    result = converter.fetch_json(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={query}&format=json") or {}
    for hit in (result.get("resultList") or {}).get("result") or []:
        if (hit.get("doi") or "").lower() == doi and hit.get("pmcid") and hit.get("isOpenAccess") == "Y":
            return f"https://www.ebi.ac.uk/europepmc/webservices/rest/{hit['pmcid']}/fullTextXML"
    return ""


def semantic_scholar_pdfs(dois):
    found = {}
    for start in range(0, len(dois), 400):
        batch = dois[start:start + 400]
        papers = converter.fetch_json("https://api.semanticscholar.org/graph/v1/paper/batch?fields=openAccessPdf",
                                      json.dumps({"ids": [f"DOI:{d}" for d in batch]}).encode()) or []
        for doi, paper in zip(batch, papers):
            found[doi] = ((paper or {}).get("openAccessPdf") or {}).get("url") or ""
    return found


def head(url):
    """(status, content type, size) of one HEAD request; never downloads the body."""
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "screening-prototype-experiment"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.headers.get("Content-Type", ""), response.headers.get("Content-Length", "")
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Content-Type", "") if error.headers else "", ""
    except Exception as error:  # timeouts, DNS, TLS: recorded, not fatal
        return type(error).__name__, "", ""


def candidates(doi, work, cache, s2, offline=False):
    out = []
    xml = (cache.get(f"epmc:{doi}", "") if offline else
           cached(cache, f"epmc:{doi}", lambda: europe_pmc_xml(doi))) if doi else ""
    if xml:
        out.append(("europe_pmc", xml))
    out += [("openalex", url) for url in openalex_pdfs(work or {})]
    if s2.get(doi):
        out.append(("semantic_scholar", s2[doi]))
    seen, unique = set(), []
    for source, url in out:
        if url not in seen:
            seen.add(url)
            unique.append((source, url))
    return unique


def save_cache(path, cache):
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(dict(cache), indent=1, sort_keys=True), encoding="utf-8")
    pending.replace(path)


def build(review, folder, base, heldout_n, dev_n, seed, offline=False, skip_head=False):
    selected, population = selection(review, folder, heldout_n, dev_n, seed)
    works = {}
    for archive in sorted(folder.glob("works_*.zip")):
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                for work in json.loads(bundle.read(name)):
                    works[work["id"].lower()] = work
    cache_path = folder / "fulltext_sources.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    dois = sorted({r["DOI"].lower() for r in selected if r["DOI"]})
    missing = [d for d in dois if f"s2:{d}" not in cache]
    if missing and not offline:
        try:
            for doi, url in semantic_scholar_pdfs(missing).items():
                cache[f"s2:{doi}"] = url
            save_cache(cache_path, cache)
        except converter.Unavailable:
            print("Semantic Scholar was unavailable; rerun to include it.", file=sys.stderr)
    s2 = {d: cache.get(f"s2:{d}", "") for d in dois}
    old_manifest_path = base / "fulltext" / "manifest.csv"
    old_rows = {}
    if old_manifest_path.exists():
        with old_manifest_path.open(newline="", encoding="utf-8") as handle:
            old_rows = {row["openalex_id"].lower(): row for row in csv.DictReader(handle)}

    def row_for(r):
        set_name = r["set"]
        doi = r["DOI"].lower()
        found = candidates(doi, works.get(r["openalex_id"].lower()), cache, s2, offline=offline)
        best_source, best_url = found[0] if found else ("", "")
        old = old_rows.get(r["openalex_id"].lower(), {})
        status, ctype, size = ((old.get("head_status", ""), old.get("content_type", ""), old.get("size_bytes", ""))
                               if (offline or skip_head) and old.get("best_url") == best_url else
                               ("", "", "") if offline or skip_head or not best_url else head(best_url))
        return {"set": set_name, "openalex_id": r["openalex_id"], "doi": doi, "title": r["Title"],
                "final_label": r["final_label"], "sources": ";".join(s for s, _ in found), "best_source": best_source,
                "best_url": best_url, "head_status": status, "content_type": ctype, "size_bytes": size}

    rows = [None] * len(selected)
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(row_for, row): index for index, row in enumerate(selected)}
        for completed, future in enumerate(as_completed(futures), 1):
            rows[futures[future]] = future.result()
            if not offline and completed % 25 == 0:
                save_cache(cache_path, cache)
                print(f"  source lookup: {completed}/{len(selected)}", file=sys.stderr, flush=True)
    if not offline:
        save_cache(cache_path, cache)
    out = base / "fulltext"
    converter.write_csv(out / "selection.csv", SELECTION_COLUMNS, selected)
    converter.write_csv(out / "manifest.csv", COLUMNS, rows)
    summary = summarize(rows)
    (out / "manifest.json").write_text(json.dumps({"review": review, "seed": seed, "heldout_target": heldout_n,
                                                    "dev_target": dev_n, "population": population,
                                                    "sampling": "final-label-stratified; abstracts and PDF availability ignored",
                                                    "source_lookup": "cache_only" if offline else
                                                    "live_links_no_head" if skip_head else "live",
                                                    "head_check": "skipped; unchanged historical statuses retained" if skip_head
                                                    else "skipped" if offline else "live",
                                                    **summary}, indent=2) + "\n", encoding="utf-8")
    return summary


def summarize(rows):
    def ok(r):
        return str(r["head_status"]) == "200"

    summary = {}
    for set_name in ("heldout", "dev"):
        part = [r for r in rows if r["set"] == set_name]
        finals = [r for r in part if str(r["final_label"]) == "1"]
        summary[set_name] = {
            "papers": len(part), "final_includes": len(finals),
            "with_free_source": sum(1 for r in part if r["best_url"]),
            "reachable": sum(1 for r in part if ok(r)),
            "finals_reachable": sum(1 for r in finals if ok(r)),
            "by_source": {s: sum(1 for r in part if r["best_source"] == s and ok(r))
                          for s in ("europe_pmc", "openalex", "semantic_scholar")},
            "blocked_or_failed": sum(1 for r in part if r["best_url"] and not ok(r)),
        }
    sizes = [int(r["size_bytes"]) for r in rows if ok(r) and str(r["size_bytes"]).isdigit()]
    summary["reachable_size_mb_known"] = round(sum(sizes) / 1e6, 1)
    summary["reachable_with_known_size"] = len(sizes)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0, help="split seed of the experiment folder (default 0)")
    parser.add_argument("--heldout", type=int, default=200, help="held-out papers including every final include (default 200)")
    parser.add_argument("--dev", type=int, default=200, help="development-pool papers (default 200)")
    parser.add_argument("--cache", type=Path, default=ROOT / ".local" / "synergy-cache")
    parser.add_argument("--offline", action="store_true", help="Use cached links only; skip public API and HEAD requests")
    parser.add_argument("--skip-head", action="store_true", help="Refresh public source links without probing each link")
    args = parser.parse_args(argv)
    folder = converter.download(args.review, converter.DEFAULT_REF, args.cache)
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}"
    summary = build(args.review, folder, base, args.heldout, args.dev, args.seed,
                    offline=args.offline, skip_head=args.skip_head)
    print(f"{base / 'fulltext' / 'manifest.csv'}")
    for set_name in ("heldout", "dev"):
        s = summary[set_name]
        print(f"  {set_name}: {s['papers']} papers ({s['final_includes']} final includes); free source {s['with_free_source']},"
              f" reachable {s['reachable']} (finals {s['finals_reachable']}); by source {s['by_source']};"
              f" blocked or failed {s['blocked_or_failed']}")
    print(f"  known size of reachable files: {summary['reachable_size_mb_known']} MB"
          f" ({summary['reachable_with_known_size']} files report a size)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
