import io
import json
import shutil
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings

from screening.imports import owner_workspace
from screening.models import Participant, Resume, ResumeFormatJob, Workspace
from screening.runs import create_run
from screening.seeds import load_pack

EXAMPLE = Path(__file__).resolve().parents[3] / "seed" / "example"
OPENAI = dict(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=False, SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol",
              SCREENING_REASONING_EFFORT="low", SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)


class SeedTestCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.local = Path(directory.name) / "local"
        self.local.mkdir()
        local = override_settings(LOCAL_DIR=self.local)
        local.enable()
        self.addCleanup(local.disable)
        self.tmp = Path(directory.name)

    def participants(self, *codes, seed=EXAMPLE):
        call_command("setup_participants", *codes, seed=str(seed), stdout=io.StringIO())
        rows = (self.local / "participant-credentials.txt").read_text().splitlines()
        return {line.split("\t")[0]: line.split("\t")[1] for line in rows[1:]}

    def pack(self, mutate):
        """Copy the example pack and change its manifest."""
        root = self.tmp / f"pack-{uuid.uuid4().hex[:6]}"
        shutil.copytree(EXAMPLE, root)
        manifest = json.loads((root / "seed.json").read_text())
        mutate(manifest)
        (root / "seed.json").write_text(json.dumps(manifest))
        return root


class SeedPackTests(SeedTestCase):
    def test_example_pack_loads_in_order_with_readable_names(self):
        pack = load_pack(EXAMPLE)
        self.assertEqual(pack["version"], "example-v1")
        self.assertEqual(len(pack["fingerprint"]), 64)
        self.assertEqual(pack["fingerprint"], load_pack(EXAMPLE)["fingerprint"])
        resume, evidence = pack["workspaces"]
        self.assertEqual([s["name"] for s in resume["sources"]], ["Riley Chen", "Morgan Vale"])
        self.assertEqual([s["name"] for s in evidence["sources"]], ["Benefits portal follow-up", "Digital ID evidence review"])
        self.assertEqual(evidence["sources"][0]["metadata"]["year"], "2026")
        self.assertTrue(all(c["strict"] and c["weight"] == "medium" for c in resume["criteria"]))
        self.assertFalse(resume["ai_formatting"])

    def test_changed_content_changes_fingerprint(self):
        root = self.pack(lambda m: None)
        before = load_pack(root)["fingerprint"]
        (root / "resumes" / "03-Extra.txt").write_text("Another fictional resume.")
        self.assertNotEqual(load_pack(root)["fingerprint"], before)

    def test_full_text_pack_uses_frozen_paper_text_and_requires_every_row(self):
        root = self.pack(lambda m: m["workspaces"][1].update(text_scope="full_text"))
        source = root / "studies.csv"
        import csv
        with source.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row.pop("Abstract")
            row["Full Text"] = f"Full paper for {row['Title']}. Methods and results."
        # Longer than Python's default 131,072-character CSV field limit, within MAX_TEXT_CHARS.
        rows[0]["Full Text"] += " Results." * 16_000
        with source.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        pack = load_pack(root)
        evidence = pack["workspaces"][1]
        self.assertEqual(evidence["text_scope"], "full_text")
        self.assertTrue(evidence["sources"][0]["text"].startswith("Full paper"))
        self.assertGreater(len(evidence["sources"][0]["text"]), 131_072)
        self.assertEqual(evidence["sources"][0]["metadata"]["text_scope"], "full_text")
        rows[1]["Full Text"] = ""
        with source.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with self.assertRaisesRegex(ValueError, "Row 2 needs"):
            load_pack(root)

    def test_invalid_packs_are_rejected_before_anything_is_written(self):
        cases = [
            lambda m: m.update(version="has spaces"),
            lambda m: m["workspaces"][0].update(sources="../outside"),
            lambda m: m["workspaces"][0].update(criteria=[]),
            lambda m: m["workspaces"][0]["criteria"][0].update(weight="huge"),
            lambda m: m["workspaces"][1].update(kind="resume"),
            lambda m: m["workspaces"][0].update(ai_formatting="yes"),
            lambda m: m["workspaces"][0].update(order="shuffled"),
        ]
        for mutate in cases:
            with self.subTest(mutate=mutate), self.assertRaises(CommandError):
                self.participants("P99", seed=self.pack(mutate))
        self.assertFalse(get_user_model().objects.exists())


class ParticipantSetupTests(SeedTestCase):
    def test_each_participant_gets_an_identical_private_copy_and_can_sign_in(self):
        codes = self.participants("P01", "P02")
        self.assertEqual(set(codes), {"P01", "P02"})
        path = self.local / "participant-credentials.txt"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(path.read_text().startswith("code\taccess_code\tseed_version\tcreated_at\n"))
        texts = {}
        for code in codes:
            participant = Participant.objects.get(user__username=code)
            self.assertEqual(participant.seed_version, "example-v1")
            workspaces = list(Workspace.objects.filter(owner=participant.user).order_by("created_at"))
            self.assertEqual([w.kind for w in workspaces], ["resume", "evidence"])
            self.assertEqual(workspaces[0].seed, {"version": "example-v1", "fingerprint": participant.seed_fingerprint,
                                                  "ai_formatting": False, "order": "fixed"})
            self.assertEqual(workspaces[0].criteria.count(), 3)
            texts[code] = [(r.name, r.resume_text) for r in Resume.objects.filter(workspace__owner=participant.user).order_by("workspace__created_at", "source_key")]
        self.assertEqual(texts["P01"], texts["P02"])
        client = Client(HTTP_HOST="127.0.0.1:8000")
        response = client.post("/api/login/", {"username": "P01", "password": codes["P01"]}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["user"], response.json()["participant"], response.json()["workspace"]["kind"]), ("P01", True, "resume"))

    def test_existing_accounts_are_never_changed(self):
        first = self.participants("P01")
        with self.assertRaisesRegex(CommandError, "Already exists, nothing created: P01"):
            self.participants("P01", "P02")
        self.assertFalse(get_user_model().objects.filter(username="P02").exists())
        self.assertEqual(self.participants("P03")["P01"], first["P01"])
        for codes in (("owner",), ("P04", "P04"), ("bad code",)):
            with self.subTest(codes=codes), self.assertRaises(CommandError):
                self.participants(*codes)


@override_settings(**OPENAI)
class SeededPilotTests(SeedTestCase):
    def test_pilots_freeze_seed_and_skip_ai_formatting_by_default(self):
        self.participants("P01")
        workspace = Workspace.objects.get(owner__username="P01", kind="resume")
        run, _ = create_run(workspace, {"count": 2, "request_id": str(uuid.uuid4())})
        self.assertEqual(run.settings_snapshot["seed"]["version"], "example-v1")
        self.assertEqual([i.input_snapshot["name"] for i in run.items.order_by("position")], ["Riley Chen", "Morgan Vale"])
        self.assertFalse(ResumeFormatJob.objects.exists())

    def test_full_text_run_freezes_prompt_and_scope(self):
        import csv
        root = self.pack(lambda m: m["workspaces"][1].update(text_scope="full_text"))
        source = root / "studies.csv"
        with source.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row["Full Text"] = f"Full paper for {row['Title']}. Methods and results."
        with source.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        self.participants("P01", seed=root)
        workspace = Workspace.objects.get(owner__username="P01", kind="evidence")
        run, _ = create_run(workspace, {"count": 1, "request_id": str(uuid.uuid4())})
        self.assertEqual(run.settings_snapshot["prompt"], "evidence-fulltext-screening-v2")
        self.assertEqual(run.settings_snapshot["seed"]["text_scope"], "full_text")
        self.assertEqual(run.items.first().input_snapshot["metadata"]["text_scope"], "full_text")

    def test_every_participant_gets_the_same_order_even_when_the_app_requests_routing(self):
        self.participants("P01", "P02")
        orders = {}
        for code in ("P01", "P02"):
            for count in (1, 2):
                workspace = Workspace.objects.get(owner__username=code, kind="evidence")
                run, _ = create_run(workspace, {"count": count, "request_id": str(uuid.uuid4()), "routing": True})
                self.assertEqual((run.total, run.settings_snapshot["target"], run.settings_snapshot["resume_order"]), (count, count, "seed-fixed"))
                orders[code, count] = [i.input_snapshot["name"] for i in run.items.order_by("position")]
        self.assertEqual(orders["P01", 2], ["Benefits portal follow-up", "Digital ID evidence review"])
        self.assertEqual(orders["P01", 1], ["Benefits portal follow-up"])
        self.assertEqual(orders["P01", 2], orders["P02", 2])
        with self.assertRaisesRegex(ValueError, "not enough"):
            create_run(Workspace.objects.get(owner__username="P01", kind="evidence"), {"count": 3, "request_id": str(uuid.uuid4()), "routing": True})

    def test_pack_can_opt_back_into_routing(self):
        self.participants("P01", seed=self.pack(lambda m: m["workspaces"][1].update(order="routed")))
        run, _ = create_run(Workspace.objects.get(owner__username="P01", kind="evidence"), {"count": 2, "request_id": str(uuid.uuid4()), "routing": True})
        self.assertEqual((run.total, run.settings_snapshot["resume_order"]), (1, "reviewer-routed"))

    def test_pack_can_opt_in_to_ai_formatting(self):
        self.participants("P01", seed=self.pack(lambda m: m["workspaces"][0].update(ai_formatting=True)))
        create_run(Workspace.objects.get(owner__username="P01", kind="resume"), {"count": 1, "request_id": str(uuid.uuid4())})
        self.assertEqual(ResumeFormatJob.objects.count(), 1)


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=True, LOCAL_KEY_SETUP_ENABLED=True)
class OwnerSeparationTests(SeedTestCase):
    def setUp(self):
        super().setUp()
        self.owner = get_user_model().objects.create_user(username="owner")
        Workspace.objects.create(owner=self.owner)
        self.codes = self.participants("P01", "P02")

    def test_owner_keeps_auto_sign_in_settings_and_imports(self):
        data = Client(HTTP_HOST="127.0.0.1:8000").get("/api/session/").json()
        self.assertEqual((data["user"], data["participant"], data["canManageSettings"]), ("owner", False, True))
        self.assertEqual(owner_workspace("resume").owner, self.owner)

    def test_participants_cannot_reach_owner_controls(self):
        client = Client(HTTP_HOST="127.0.0.1:8000")
        client.force_login(get_user_model().objects.get(username="P01"))
        data = client.get("/api/session/").json()
        self.assertEqual((data["user"], data["participant"], data["canManageSettings"]), ("P01", True, False))
        post = lambda path, payload: client.post(path, payload, content_type="application/json")
        self.assertEqual(post("/api/settings/", {"demo": True}).status_code, 403)
        self.assertEqual(post("/api/settings/", {"api_key": "sk-participant-attempt"}).status_code, 403)
        self.assertEqual(post("/api/resumes/format/", {}).status_code, 403)
        self.assertEqual(client.post("/api/resumes/upload/", {}).status_code, 403)
        self.assertEqual(client.get("/api/dev/signals/").status_code, 403)
        self.assertFalse((self.local / "openai-api-key").exists())

    def test_participants_keep_rubric_suggestions_and_see_only_seeded_workspaces(self):
        client = Client(HTTP_HOST="127.0.0.1:8000")
        self.participants("P10", seed=self.pack(lambda m: m.update(workspaces=m["workspaces"][:1])))  # Resumes only.
        user = get_user_model().objects.get(username="P10")
        client.force_login(user)
        # Generate suggestion in rubric review uses refinement mode.
        self.assertEqual(client.get("/api/dev/signals/?mode=refinement").status_code, 200)
        self.assertEqual([w["kind"] for w in client.get("/api/session/").json()["workspaces"]], ["resume"])
        response = client.post("/api/workspace/", {"kind": "evidence"}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Workspace.objects.filter(owner=user, kind="evidence").exists())
        owner = Client(HTTP_HOST="127.0.0.1:8000")
        self.assertEqual(len(owner.get("/api/session/").json()["workspaces"]), 3)  # The owner still sees every kind.
