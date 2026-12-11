import time
import uuid
from django.core.management.base import BaseCommand, CommandError
from screening.models import RunResume
from screening import formatting
from screening.providers.openai import api_key
from screening.providers.types import ProviderError
from screening.worker import process_attempt, process_next, process_test_next, recover_interrupted, retry_item, worker_lock

PROVIDER_COOLDOWN_ERRORS = {
    'authentication', 'rate_limit', 'organization_spend_limit_exceeded',
    'project_spend_limit_exceeded', 'organization_usage_limit_exceeded',
    'credit_balance_exhausted', 'insufficient_quota',
}


class Command(BaseCommand):
    help = "Keep processing saved pending work. Failed calls are saved and never automatically repeated."

    def add_arguments(self, parser):
        parser.add_argument("--wait-for-key", action="store_true", help="Wait for initial UI key setup before processing work.")
        parser.add_argument("--once", action="store_true", help="Drain currently pending work, then exit.")
        parser.add_argument("--max-items", type=int, help="Stop after this many attempts (use 1 for a live smoke test).")
        parser.add_argument("--run", type=uuid.UUID, help="Process only this run UUID.")
        parser.add_argument("--retry-item", type=uuid.UUID, help="Explicitly retry one failed/interrupted run-resume UUID and exit. May repeat a billed request.")

    def handle(self, *args, **options):
        if options["max_items"] is not None and options["max_items"] < 1:
            raise CommandError("--max-items must be positive.")
        if options["retry_item"] and (options["run"] or options["max_items"]):
            raise CommandError("Use --retry-item on its own; it processes only the requested item.")
        bounded = bool(options['once'] or options['retry_item'] or options['max_items'])
        try:
            with worker_lock():
                recovered = recover_interrupted()
                if recovered:
                    self.stdout.write(f"Marked {recovered} interrupted attempts for explicit review/retry.")
                formatting_recovered = formatting.recover_interrupted()
                if formatting_recovered:
                    self.stdout.write(f"Marked {formatting_recovered} interrupted resume formatting jobs. Saved resume text was kept.")
                key = self.read_key(options['wait_for_key'])
                if options["retry_item"]:
                    retry = retry_item(options["retry_item"])
                    self.stdout.write(f"Explicit retry queued for item {retry.run_resume_id}. Previous attempt retained.")
                    # Restrict the claim to this exact new attempt, not other pending resumes.
                    attempt = process_attempt(retry, key)
                    self.report(attempt, stop_on_error=True)
                    return
                count = 0
                self.stdout.write("OpenAI worker ready. Processing saved pending inputs; Ctrl+C stops it. No automatic retries.")
                while True:
                    key = self.read_key(options['wait_for_key'] and not bounded)
                    # Interactive screening takes precedence over the bulk layout queue.
                    # claim_next already excludes resumes still awaiting their own layout.
                    attempt = process_next(key, options["run"])
                    if attempt:
                        count += 1
                        self.report(attempt, stop_on_error=bounded)
                        if options["max_items"] and count >= options["max_items"]:
                            return
                        if attempt.status != 'completed':
                            self.cooldown(attempt.error_code)
                        continue
                    test_attempt = process_test_next(key, options["run"])
                    if test_attempt:
                        count += 1
                        self.stdout.write(f"Rubric test {test_attempt.test_id}, item {test_attempt.run_resume_id}: {test_attempt.status} (attempt {test_attempt.number})")
                        if options["max_items"] and count >= options["max_items"]:
                            return
                        if test_attempt.status != 'completed':
                            self.stderr.write(f"{test_attempt.error} This test item requires an explicit retry from the Testing screen.")
                            if bounded:
                                raise CommandError(test_attempt.error)
                            self.cooldown(test_attempt.error_code)
                        continue
                    format_job = formatting.process_next(key) if not options["run"] else None
                    if format_job:
                        count += 1
                        self.report_formatting(format_job, stop_on_error=bounded)
                        if options["max_items"] and count >= options["max_items"]:
                            return
                        if format_job.status != 'completed':
                            self.cooldown(format_job.error_code)
                        continue
                    if options["once"]:
                        self.stdout.write("No pending OpenAI work. Completed and failed attempts were not repeated.")
                        return
                    else:
                        time.sleep(2)
        except KeyboardInterrupt:
            self.stdout.write("Worker stopped. Saved results are retained.")
        except (ProviderError, ValueError, RunResume.DoesNotExist) as exc:
            raise CommandError(str(exc)) from None
        except CommandError:
            raise
        except Exception:
            raise CommandError("Worker stopped unexpectedly. Any in-flight request requires review before retrying.") from None

    def read_key(self, wait):
        waiting = False
        while True:
            try:
                return api_key()  # Read only by the worker, never the browser or serializer.
            except ProviderError as exc:
                if not wait or exc.code != 'missing_api_key':
                    raise
                if not waiting:
                    self.stdout.write('Worker online; waiting for an OpenAI key in Local settings.')
                    waiting = True
                time.sleep(2)

    def cooldown(self, code):
        seconds = 30 if code in PROVIDER_COOLDOWN_ERRORS else 2
        self.stdout.write(f'Worker remains online. Checking for other queued work in {seconds} seconds; the failed request will not be repeated.')
        time.sleep(seconds)

    def report(self, attempt, stop_on_error=False):
        self.stdout.write(f"Item {attempt.run_resume_id}: {attempt.status} (attempt {attempt.number})")
        if attempt.status != "completed":
            message = f"{attempt.error} Retry this item explicitly with --retry-item {attempt.run_resume_id} after resolving the issue."
            if stop_on_error:
                raise CommandError(message)
            self.stderr.write(message)

    def report_formatting(self, job, stop_on_error=False):
        self.stdout.write(f"Resume formatting {job.resume_id}: {job.status}")
        if job.status != 'completed':
            message = f'{job.error} Saved resume text was kept; this formatting job will not be repeated.'
            if stop_on_error and (job.status == 'interrupted' or job.error_code in PROVIDER_COOLDOWN_ERRORS):
                raise CommandError(message)
            self.stderr.write(message)
