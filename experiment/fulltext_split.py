"""Freeze the full-text pool and split it into a fixed test set, a dev pool and ablation dev sets.

    python3 experiment/fulltext_split.py Cozim-Melges_2024 --accept W3033208552 W2524351615
    python3 experiment/fulltext_split.py Cozim-Melges_2024 --check

Pool: every selected paper whose audited text has status ok, plus papers flagged for review
that were checked by hand and named with --accept. The pool is split once, seeded and stratified
by final label, into a test set (scoring only) and a dev pool (what the participant may read).
The ablation's fixed dev sets are drawn from the dev pool at set include counts, with three
rotations per count that overlap as little as possible.

Writes `fulltext/split/` under the experiment folder: test.csv, dev_pool.csv, ablation.csv and
manifest.json. A rerun with the same inputs reports "unchanged"; if the result would differ,
the script refuses to overwrite the frozen split.
"""

import argparse
import csv
import hashlib
import io
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_SIZE = 165
DEV_SET_SIZE = 50
ABLATION_INCLUDES = {"r10": 5, "r20": 10, "r40": 20}
ROTATIONS = 3
COLUMNS = ["openalex_id", "final_label", "title", "doi", "former_set", "text_file", "audit_status"]
ABLATION_COLUMNS = ["dev_set", "include_target", "rotation", "position", "openalex_id", "final_label"]


def short_id(openalex_id):
    return openalex_id.rstrip("/").rsplit("/", 1)[-1].upper()


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def pool(selection, extraction, accepted):
    """Selected papers with usable text, sorted by OpenAlex ID; raises on unknown or unflagged --accept IDs."""
    audits = {r["openalex_id"]: r for r in extraction}
    by_short = {short_id(r["openalex_id"]): r for r in selection}
    unknown = sorted(set(accepted) - set(by_short))
    if unknown:
        raise ValueError(f"--accept names papers outside the selection: {', '.join(unknown)}")
    rows = []
    for source in selection:
        audit = audits.get(source["openalex_id"], {})
        status = audit.get("status", "missing")
        sid = short_id(source["openalex_id"])
        if sid in accepted and status != "review":
            raise ValueError(f"--accept {sid}: its audit status is {status!r}, not 'review'.")
        if status == "ok" or (status == "review" and sid in accepted):
            if not audit.get("text_file"):
                raise ValueError(f"{sid}: usable audit row has no text file.")
            rows.append({"openalex_id": source["openalex_id"], "final_label": str(int(source["final_label"])),
                         "title": source["Title"], "doi": source.get("DOI", ""), "former_set": source["set"],
                         "text_file": audit["text_file"], "audit_status": status})
    return sorted(rows, key=lambda r: r["openalex_id"])


def split(rows, test_size, review, seed):
    """(test, dev_pool): seeded, stratified by final label, each sorted by OpenAlex ID."""
    if test_size >= len(rows):
        raise ValueError(f"Test size {test_size} leaves no dev pool from {len(rows)} papers.")
    rng = random.Random(f"{review}:fulltext-split:{seed}")
    includes = [r for r in rows if r["final_label"] == "1"]
    others = [r for r in rows if r["final_label"] != "1"]
    rng.shuffle(includes)
    rng.shuffle(others)
    test_includes = round(test_size * len(includes) / len(rows))
    test = includes[:test_includes] + others[:test_size - test_includes]
    dev = includes[test_includes:] + others[test_size - test_includes:]
    key = lambda r: r["openalex_id"]
    return sorted(test, key=key), sorted(dev, key=key)


def rotations(items, k, count):
    """`count` chunks of k items taken in turn around `items`, so overlap between chunks is as small as possible."""
    if k > len(items):
        raise ValueError(f"Cannot draw {k} papers from {len(items)}.")
    return [[items[(r * k + i) % len(items)] for i in range(k)] for r in range(count)]


def ablation(dev, review, seed, size=DEV_SET_SIZE, targets=ABLATION_INCLUDES, count=ROTATIONS):
    """Rows of the fixed dev sets: for each include target, `count` rotations of `size` papers in a seeded order."""
    includes = [r for r in dev if r["final_label"] == "1"]
    others = [r for r in dev if r["final_label"] != "1"]
    out = []
    for name, k in targets.items():
        rng = random.Random(f"{review}:fulltext-ablation:{seed}:{name}")
        inc, oth = includes[:], others[:]
        rng.shuffle(inc)
        rng.shuffle(oth)
        for r, (chosen_inc, chosen_oth) in enumerate(zip(rotations(inc, k, count), rotations(oth, size - k, count))):
            papers = chosen_inc + chosen_oth
            rng.shuffle(papers)
            out += [{"dev_set": f"{name}-{r}", "include_target": k, "rotation": r, "position": p,
                     "openalex_id": row["openalex_id"], "final_label": row["final_label"]}
                    for p, row in enumerate(papers)]
    return out


def csv_text(fields, rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def counts(rows):
    return {"papers": len(rows), "final_includes": sum(r["final_label"] == "1" for r in rows)}


def plan(fulltext, review, seed, accepted, test_size=TEST_SIZE):
    """{file name: text} for the frozen split; nothing written."""
    selection = read_csv(fulltext / "selection.csv")
    rows = pool(selection, read_csv(fulltext / "extraction.csv"), accepted)
    test, dev = split(rows, test_size, review, seed)
    sets = ablation(dev, review, seed)
    if {r["openalex_id"] for r in test} & {r["openalex_id"] for r in dev}:
        raise ValueError("Test set and dev pool overlap.")
    if not {r["openalex_id"] for r in sets} <= {r["openalex_id"] for r in dev}:
        raise ValueError("An ablation dev set contains a paper outside the dev pool.")
    files = {"test.csv": csv_text(COLUMNS, test), "dev_pool.csv": csv_text(COLUMNS, dev),
             "ablation.csv": csv_text(ABLATION_COLUMNS, sets)}
    manifest = {
        "review": review, "seed": seed, "selected": len(selection), "pool": counts(rows),
        "excluded": len(selection) - len(rows), "accepted_after_review": sorted(accepted),
        "test": counts(test), "dev_pool": counts(dev),
        "ablation": {"dev_set_size": DEV_SET_SIZE, "include_targets": ABLATION_INCLUDES, "rotations": ROTATIONS},
        "inputs_sha256": {name: hashlib.sha256((fulltext / name).read_bytes()).hexdigest()
                          for name in ("selection.csv", "extraction.csv")},
        "files_sha256": {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()},
    }
    files["manifest.json"] = json.dumps(manifest, indent=2) + "\n"
    return files, manifest


def write(out, files):
    """'written' or 'unchanged'; refuses to replace a frozen split with different content."""
    if out.exists():
        present = {path.name for path in out.iterdir()}
        same = present == set(files) and all((out / n).read_text(encoding="utf-8") == t for n, t in files.items())
        if same:
            return "unchanged"
        raise ValueError(f"{out} already holds a different split; it is frozen. Move it aside to rebuild.")
    out.mkdir(parents=True)
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    return "written"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0, help="experiment folder seed, also seeds the split")
    parser.add_argument("--accept", nargs="*", default=[], metavar="ID",
                        help="OpenAlex IDs (e.g. W3033208552) flagged for review and checked by hand")
    parser.add_argument("--check", action="store_true", help="print the counts without writing")
    args = parser.parse_args(argv)
    fulltext = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}" / "fulltext"
    try:
        files, manifest = plan(fulltext, args.review, args.seed, {short_id(a) for a in args.accept})
        for part in ("pool", "test", "dev_pool"):
            print(f"{part}: {manifest[part]['papers']} papers, {manifest[part]['final_includes']} final includes")
        print(f"excluded without usable text: {manifest['excluded']}")
        if not args.check:
            print(f"{write(fulltext / 'split', files)}: {fulltext / 'split'}")
        return 0
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
