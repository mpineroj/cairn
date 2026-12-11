"""Build label-free full-text seed packs and the test-set evaluation input from the frozen split.

    python3 experiment/fulltext_pack.py Cozim-Melges_2024 --check
    python3 experiment/fulltext_pack.py Cozim-Melges_2024

Reads `fulltext/split/` (written by fulltext_split.py) and refuses to build if the split's
files or its inputs (selection.csv, extraction.csv) changed after it was frozen. Writes
`fulltext/ready/`:

    main/pack/                    dev pool (150 papers): what the participant may read
    main/rubrics/<rubric>/pack/   the same papers with each frozen starting rubric
    main/gold/dev.csv             position → paper → final label (never inside a pack)
    ablation/<set>/...            the same layout for each fixed 50-paper ablation dev set
    test/test.csv                 test set with labels and full text, for evaluate_heldout
    provenance.json               counts and hashes

Every rubric pack shares its papers file with the base pack (hard link where possible).
"""

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDY_COLUMNS = ["Title", "Authors", "Year", "Venue", "DOI", "Full Text"]
GOLD_COLUMNS = ["position", "openalex_id", "final_label"]
TEST_COLUMNS = ["openalex_id", "label", "final_label", "abstract_label", *STUDY_COLUMNS]
MAX_TEXT_CHARS = 200000


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_split(base):
    """{"test": [...], "dev": [...], "ablation": {set: [...]}}, each paper with metadata and text, in split order."""
    fulltext = base / "fulltext"
    folder = fulltext / "split"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files_sha256"].items():
        if sha256(folder / name) != digest:
            raise ValueError(f"split/{name} changed after the split was frozen.")
    for name, digest in manifest["inputs_sha256"].items():
        if sha256(fulltext / name) != digest:
            raise ValueError(f"{name} changed after the split was frozen; check the split before building packs.")
    selection = {r["openalex_id"]: r for r in read_csv(fulltext / "selection.csv")}

    def paper(row):
        source = selection.get(row["openalex_id"])
        if source is None or str(int(source["final_label"])) != row["final_label"]:
            raise ValueError(f"{row['openalex_id']}: missing from selection.csv or its final label differs.")
        # Some PDF extractions contain NUL bytes, which CSV can't hold; the app strips them from text files too.
        text = (fulltext / "text" / row["text_file"]).read_text(encoding="utf-8").replace("\x00", "").strip()
        if not text or len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"{row['openalex_id']}: extracted text must contain 1–{MAX_TEXT_CHARS:,} characters.")
        return {"openalex_id": row["openalex_id"], "final_label": row["final_label"], "source": source, "text": text}

    test = [paper(r) for r in read_csv(folder / "test.csv")]
    dev = [paper(r) for r in read_csv(folder / "dev_pool.csv")]
    by_id = {p["openalex_id"]: p for p in dev}
    ablation = {}
    for row in read_csv(folder / "ablation.csv"):
        if row["openalex_id"] not in by_id:
            raise ValueError(f"Ablation set {row['dev_set']} contains a paper outside the dev pool.")
        ablation.setdefault(row["dev_set"], []).append((int(row["position"]), by_id[row["openalex_id"]]))
    ablation = {name: [p for _, p in sorted(rows, key=lambda x: x[0])] for name, rows in ablation.items()}
    return {"manifest": manifest, "test": test, "dev": dev, "ablation": ablation}


def fulltext_seed(original, suffix=""):
    evidence = next((w for w in original["workspaces"] if w.get("kind") == "evidence"), None)
    if not evidence:
        raise ValueError("Original seed pack has no evidence workspace.")
    version = original["version"] + "-ft" + suffix
    if len(version) > 40 and version.startswith("synergy-"):
        version = version[len("synergy-"):]
    if len(version) > 40:
        raise ValueError(f"Full-text seed version {version!r} exceeds the app's 40-character limit.")
    return {"version": version, "workspaces": [{**evidence, "sources": "studies.csv",
             "text_scope": "full_text", "order": "fixed"}]}


def study_row(paper):
    return {**{key: paper["source"].get(key, "") for key in STUDY_COLUMNS if key != "Full Text"}, "Full Text": paper["text"]}


def link(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def write_packs(folder, papers, base_seed, rubric_seeds, suffix):
    """Base pack, one pack per starting rubric, and the gold file for one set of papers; returns the versions."""
    write_csv(folder / "pack" / "studies.csv", STUDY_COLUMNS, [study_row(p) for p in papers])
    versions = {}
    for name, original in [("base", base_seed), *rubric_seeds]:
        pack = folder / "pack" if name == "base" else folder / "rubrics" / name / "pack"
        seed = fulltext_seed(original, suffix)
        if name != "base":
            link(folder / "pack" / "studies.csv", pack / "studies.csv")
        (pack / "seed.json").write_text(json.dumps(seed, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        versions[name] = seed["version"]
    write_csv(folder / "gold" / "dev.csv", GOLD_COLUMNS,
              [{"position": i, "openalex_id": p["openalex_id"], "final_label": p["final_label"]} for i, p in enumerate(papers)])
    return versions


def build(base, split):
    out = base / "fulltext" / "ready"
    if out.exists():
        raise ValueError(f"{out} already exists; review it before building again.")
    base_seed = json.loads((base / "pack" / "seed.json").read_text(encoding="utf-8"))
    rubric_seeds = [(path.parent.parent.name, json.loads(path.read_text(encoding="utf-8")))
                    for path in sorted((base / "rubrics").glob("*/pack/seed.json"))]
    packs = {"main": write_packs(out / "main", split["dev"], base_seed, rubric_seeds, "")}
    for name, papers in sorted(split["ablation"].items()):
        packs[f"ablation/{name}"] = write_packs(out / "ablation" / name, papers, base_seed, rubric_seeds, f"-{name}")
    write_csv(out / "test" / "test.csv", TEST_COLUMNS,
              [{"openalex_id": p["openalex_id"], "label": p["final_label"], "final_label": p["final_label"],
                "abstract_label": "", **study_row(p)} for p in split["test"]])
    provenance = {
        "split_manifest_sha256": sha256(base / "fulltext" / "split" / "manifest.json"),
        "test": len(split["test"]), "dev_pool": len(split["dev"]),
        "ablation_sets": {name: len(papers) for name, papers in sorted(split["ablation"].items())},
        "rubrics": [name for name, _ in rubric_seeds], "versions": packs,
        "main_studies_sha256": sha256(out / "main" / "pack" / "studies.csv"),
        "test_sha256": sha256(out / "test" / "test.csv"),
    }
    (out / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--check", action="store_true", help="Verify the frozen split and report counts without writing")
    args = parser.parse_args(argv)
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}"
    try:
        split = load_split(base)
        print(f"test {len(split['test'])}; dev pool {len(split['dev'])}; ablation sets {len(split['ablation'])}")
        if not args.check:
            print(build(base, split))
        return 0
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
