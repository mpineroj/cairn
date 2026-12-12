"""Pack assembly follows the frozen split and keeps labels out of participant inputs."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pack = load("fulltext_pack")
splitter = load("fulltext_split")
SELECTION = ["set", "openalex_id", "label", "final_label", "Title", "Authors", "Year", "Venue", "DOI", "Abstract"]


def experiment(base, n=315, includes=97):
    """An experiment folder with a base pack, two rubric packs, audited texts and a frozen split."""
    fulltext = base / "fulltext"
    (fulltext / "text").mkdir(parents=True)
    evidence = {"kind": "evidence", "name": "Papers", "sources": "studies.csv"}
    (base / "pack").mkdir()
    (base / "pack" / "seed.json").write_text(json.dumps({"version": "synergy-Cozim-Melges_2024-final-s0", "workspaces": [
        {**evidence, "criteria": [{"name": "Published", "instruction": "All criteria"}]}]}))
    for name, version in [("k3-r0", "synergy-Cozim-Melges_2024-final-s0-k3r0"), ("published", "synergy-Cozim-Melges_2024-final-s0-pub")]:
        (base / "rubrics" / name / "pack").mkdir(parents=True)
        (base / "rubrics" / name / "pack" / "seed.json").write_text(json.dumps({"version": version, "workspaces": [
            {**evidence, "criteria": [{"name": name, "instruction": "Drafted"}]}]}))
    selection, audit = [], []
    for i in range(n):
        oid = f"https://openalex.org/w{1000 + i}"
        label = "1" if i < includes else "0"
        selection.append({"set": "dev", "openalex_id": oid, "label": label, "final_label": label, "Title": f"Paper {i}",
                          "Authors": "A", "Year": "2020", "Venue": "J", "DOI": f"10.1/{i}", "Abstract": ""})
        audit.append({"openalex_id": oid, "status": "ok", "text_file": f"W{1000 + i}.txt"})
        (fulltext / "text" / f"W{1000 + i}.txt").write_text(f"Full text of\x00 paper {i}.")  # NUL as in real PDF text
    pack.write_csv(fulltext / "selection.csv", SELECTION, selection)
    pack.write_csv(fulltext / "extraction.csv", ["openalex_id", "status", "text_file"], audit)
    splitter.write(fulltext / "split", splitter.plan(fulltext, "R", 0, set())[0])


class FulltextPackTests(unittest.TestCase):
    def test_build_follows_split_and_separates_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            experiment(base)
            split = pack.load_split(base)
            out = pack.build(base, split)

            studies = pack.read_csv(out / "main" / "pack" / "studies.csv")
            self.assertEqual(len(studies), 150)
            self.assertEqual(list(studies[0]), pack.STUDY_COLUMNS)
            self.assertTrue(studies[0]["Full Text"].startswith("Full text of paper"))
            seed = json.loads((out / "main" / "pack" / "seed.json").read_text())
            self.assertEqual(seed["workspaces"][0]["text_scope"], "full_text")
            gold = pack.read_csv(out / "main" / "gold" / "dev.csv")
            self.assertEqual([g["openalex_id"] for g in gold], [p["openalex_id"] for p in split["dev"]])

            rubric = out / "main" / "rubrics" / "k3-r0" / "pack"
            self.assertEqual((rubric / "studies.csv").read_bytes(), (out / "main" / "pack" / "studies.csv").read_bytes())
            self.assertEqual(json.loads((rubric / "seed.json").read_text())["workspaces"][0]["criteria"][0]["name"], "k3-r0")

            self.assertEqual(sorted(p.name for p in (out / "ablation").iterdir()),
                             [f"r{r}-{i}" for r in (10, 20, 40) for i in range(3)])
            r40 = pack.read_csv(out / "ablation" / "r40-1" / "gold" / "dev.csv")
            self.assertEqual((len(r40), sum(g["final_label"] == "1" for g in r40)), (50, 20))
            self.assertEqual(len(pack.read_csv(out / "ablation" / "r40-1" / "pack" / "studies.csv")), 50)

            test = pack.read_csv(out / "test" / "test.csv")
            self.assertEqual((len(test), sum(r["label"] == "1" for r in test)), (165, 51))
            self.assertFalse({r["openalex_id"] for r in test} & {g["openalex_id"] for g in gold})

            versions = json.loads((out / "provenance.json").read_text())["versions"]
            all_versions = [v for pack_versions in versions.values() for v in pack_versions.values()]
            self.assertEqual(len(all_versions), len(set(all_versions)))
            self.assertTrue(all(len(v) <= 40 for v in all_versions))
            with self.assertRaisesRegex(ValueError, "already exists"):
                pack.build(base, split)

    def test_changed_inputs_or_split_files_block_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            experiment(base)
            extraction = base / "fulltext" / "extraction.csv"
            extraction.write_text(extraction.read_text() + "\n")
            with self.assertRaisesRegex(ValueError, "extraction.csv changed"):
                pack.load_split(base)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            experiment(base)
            test = base / "fulltext" / "split" / "test.csv"
            rows = test.read_text().splitlines(keepends=True)
            test.write_text("".join(rows[:-1]))  # one paper dropped from the test set
            with self.assertRaisesRegex(ValueError, "split/test.csv changed"):
                pack.load_split(base)


if __name__ == "__main__":
    unittest.main()
