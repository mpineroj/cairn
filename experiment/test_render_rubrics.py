"""Offline tests for render_rubrics.py: fake rubric folders, no network."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("render_rubrics", HERE / "render_rubrics.py")
renderer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)


def make_rubric(root, size, rep, definition="Adults only."):
    folder = root / f"k{size}-r{rep}"
    (folder / "pack").mkdir(parents=True)
    draft = {"rubric": folder.name, "size": size, "rep": rep, "sampled": ["Population"], "omitted": ["Language"],
             "system": "You are a researcher.", "user": 'Review title: "T"\n\nCriteria:\n1. Population',
             "answer": {"criteria": [{"name": "Population", "definition": definition}]},
             "meta": {"model": "m", "usage": {"input_tokens": 1, "output_tokens": 2}}, "model": "m", "effort": "high",
             "prompt_version": "draft-v1", "title": "A fake review",
             "published": {"Population": {"name": "Population", "include": "adults", "exclude": "children"},
                           "Language": {"name": "Language", "include": "English", "exclude": ""}}}
    (folder / "draft.json").write_text(json.dumps(draft))
    (folder / "criteria.json").write_text(json.dumps([{"name": "Population", "instruction": definition, "weight": "medium"}]))
    (folder / "pack" / "seed.json").write_text(json.dumps({"version": f"v-k{size}r{rep}", "workspaces": []}))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for size, rep in ((3, 0), (2, 1), (2, 0)):
            make_rubric(self.root, size, rep)

    def test_collect_orders_by_size_then_rep_and_keeps_everything_seen(self):
        rows = renderer.collect(self.root)
        self.assertEqual([r["rubric"] for r in rows], ["k2-r0", "k2-r1", "k3-r0"])
        first = rows[0]
        self.assertEqual(first["system"], "You are a researcher.")
        self.assertIn("1. Population", first["user"])
        self.assertEqual(first["pack_version"], "v-k2r0")
        self.assertEqual(first["published"]["Population"], {"include": "adults", "exclude": "children"})

    def test_render_embeds_data_and_cannot_be_broken_by_model_text(self):
        make_rubric(self.root, 4, 0, definition="Exclude </script><b>raw</b> text.")
        html = renderer.render(renderer.collect(self.root), "Fake_2024", 0, "src")
        self.assertIn("<title>Fake Rubric Viewer</title>", html)
        self.assertNotIn("__DATA__", html)
        self.assertEqual(html.count("</script>"), renderer.TEMPLATE.read_text().count("</script>"))
        data = json.loads(html.split("const DATA = ", 1)[1].split(";\nconst rows", 1)[0].replace("<\\/", "</"))
        self.assertEqual([r["rubric"] for r in data["rubrics"]][-1], "k4-r0")

    def test_no_rubrics_is_an_error(self):
        with self.assertRaises(SystemExit):
            renderer.render([], "Fake_2024", 0, "src")


if __name__ == "__main__":
    unittest.main()
