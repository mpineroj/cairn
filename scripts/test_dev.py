"""Exercise startup isolation with dummy processes, never the real database or model."""
import importlib.util
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).with_name("dev.py")
spec = importlib.util.spec_from_file_location("dev", SCRIPT)
dev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dev)


class StartupTests(unittest.TestCase):
    def test_busy_port_is_reported_without_stopping_listener(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            with self.assertRaisesRegex(RuntimeError, f"Port {port} is in use"):
                dev.check_ports([port])
            with socket.create_connection(("127.0.0.1", port)):
                pass

    def test_worker_crash_restarts_without_restarting_ui_and_interrupt_cleans_children(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            child = "import os,time; from pathlib import Path; Path(%r).write_text(str(os.getpid())); time.sleep(60)"
            commands = {
                "frontend": ([sys.executable, "-c", child % str(path / "frontend")], directory),
                "backend": ([sys.executable, "-c", child % str(path / "backend")], directory),
                "worker": ([sys.executable, "-c", "import os,time; from pathlib import Path; "
                    f"p=Path({str(path / 'worker')!r}); crashed=p.exists(); p.write_text(str(os.getpid())); "
                    f"Path({str(path / 'restarted')!r}).touch() if crashed else None; "
                    "time.sleep(60) if crashed else None; raise SystemExit(1)"], directory),
            }
            harness = f"import runpy; d=runpy.run_path({str(SCRIPT)!r}); d['supervise']({commands!r})"
            with (path / "log").open("w+") as log:
                parent = subprocess.Popen([sys.executable, "-u", "-c", harness], stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        log.seek(0)
                        if "Process restarted" in log.read() and all((path / n).exists() for n in ("frontend", "backend", "restarted")):
                            break
                        time.sleep(0.05)
                    else:
                        self.fail("Supervisor did not restart the crashed worker")
                    self.assertIsNone(parent.poll())
                    pids = [int((path / n).read_text()) for n in ("frontend", "backend", "worker")]
                    for pid in pids:
                        os.kill(pid, 0)
                    parent.send_signal(signal.SIGINT)
                    parent.wait(timeout=12)
                    for pid in pids:
                        with self.assertRaises(ProcessLookupError):
                            os.kill(pid, 0)
                finally:
                    if parent.poll() is None:
                        parent.send_signal(signal.SIGINT)
                        parent.wait(timeout=12)


if __name__ == "__main__":
    unittest.main()
