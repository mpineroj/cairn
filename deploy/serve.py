"""Run the HTTP server and one queue worker against the same persistent SQLite disk.

A child failure exits the container so the platform restarts both processes.
"""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def main():
    os.umask(0o077)
    backend = Path(__file__).resolve().parents[1] / "backend"
    # The persistent disk is available at runtime, not during Render's image build.
    # Finish migrations before either process can serve or claim work.
    subprocess.run([sys.executable, "manage.py", "migrate", "--noinput"], cwd=backend, check=True)
    commands = [
        [sys.executable, "-m", "gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:" + os.environ.get("PORT", "10000"), "--workers", "1", "--threads", "4", "--timeout", "360", "--access-logfile", "-"],
        [sys.executable, "manage.py", "run_worker", "--wait-for-key"],
    ]
    children = []
    stopping = False
    def stop(signum, frame):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        for command in commands:
            children.append(subprocess.Popen(command, cwd=backend))
        while not stopping:
            # A live HTTP server without its queue worker is not a healthy deployment.
            if any(child.poll() is not None for child in children):
                return 1
            time.sleep(0.5)
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        # Bound shutdown below the platform's default grace period. Interrupted model
        # attempts are recovered as uncertain on restart, never silently replayed.
        deadline = time.monotonic() + 20
        for child in children:
            try:
                child.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

if __name__ == "__main__":
    sys.exit(main())
