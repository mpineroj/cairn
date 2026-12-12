import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase, override_settings
from django.utils import timezone
from screening.models import HumanJudgment, Resume, Workspace
from screening.runs import create_run, serialize_run
from screening.services import save_criterion
from screening.worker import worker_lock, worker_running


@override_settings(DEBUG=True, SCREENING_PROVIDER="fake", FAKE_PROVIDER_ENABLED=True)
class MetricsTests(TestCase):
    def setUp(self):
        self.workspace = Workspace.objects.create(owner=get_user_model().objects.create_user(username="owner"))
        self.criterion = save_criterion(self.workspace, {"name": "Outcomes", "instruction": "Yes if measured", "strict": True})
        for i in range(3):
            Resume.objects.create(workspace=self.workspace, source_key=str(i), name=f"Resume {i}", resume_text="Evidence")
        self.run, _ = create_run(self.workspace, {"count": 3, "request_id": str(uuid.uuid4())})
        self.items = list(self.run.items.all())

    def human(self, i, decision="Include", revealed=True):
        return HumanJudgment.objects.create(run_resume=self.items[i], decision=decision, score=4,
                                            revealed_at=timezone.now() if revealed else None)

    def model(self, i, decision="Include", status="completed"):
        attempt = self.items[i].attempts.get()
        attempt.status = status
        attempt.result["decision"] = decision
        attempt.save()

    def test_counts_only_revealed_original_comparisons_and_keeps_zero_denominator(self):
        self.model(0); self.model(1); self.model(2)
        self.assertEqual(serialize_run(self.run)["metrics"]["agreement"], {"matches": 0, "compared": 0})
        j = self.human(0)
        self.human(1, "Exclude", revealed=False)
        self.human(2, "Exclude")
        j.overall_override = "Exclude"
        j.overrides = {str(self.criterion.pk): "No"}
        j.save()
        metrics = serialize_run(self.run)["metrics"]
        self.assertEqual(metrics["agreement"], {"matches": 1, "compared": 2})
        self.assertEqual(metrics["criteria"][str(self.criterion.pk)], {"version": 1, "reviewed": 2, "overrides": 1})
        self.assertNotIn("result", serialize_run(self.run))
        # A detail read releases the submitted second comparison and includes it exactly once.
        self.assertEqual(serialize_run(self.run, detail=True)["metrics"]["agreement"], {"matches": 1, "compared": 3})
        self.assertEqual(serialize_run(self.run)["metrics"]["agreement"], {"matches": 1, "compared": 3})

    def test_unset_failed_and_pending_results_are_not_disagreement(self):
        for i in range(3):
            self.human(i)
        self.model(0, None)
        self.model(1, status="interrupted")
        self.model(2, status="pending")
        m = serialize_run(self.run)["metrics"]
        self.assertEqual(m["agreement"], {"matches": 0, "compared": 0})
        self.assertEqual(m["progress"], dict(submitted=3, revealed=1, completed=1, failed=1, pending=1, running=0))

    def test_metrics_keep_saved_criterion_version_after_edit(self):
        self.human(0)
        save_criterion(self.workspace, {"name": "New", "instruction": "New", "strict": True, "expected_version": 1}, self.criterion.pk)
        self.assertEqual(serialize_run(self.run)["metrics"]["criteria"][str(self.criterion.pk)]["version"], 1)


class WorkerStatusTests(SimpleTestCase):
    def test_lock_probe_reports_running_only_while_lock_held(self):
        with TemporaryDirectory() as directory, override_settings(DATABASES={"default": {"NAME": Path(directory) / "test.sqlite3"}}):
            self.assertFalse(worker_running())
            with worker_lock():
                self.assertTrue(worker_running())
            self.assertFalse(worker_running())
