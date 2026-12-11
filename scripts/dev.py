"""Local app supervisor. Restarts the worker process without requeuing failed requests."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def check_ports(ports):
    for port in ports:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                raise RuntimeError(f"Port {port} is in use. Stop the existing frontend/backend, then run make dev again. No existing process was stopped.") from None


def stream(name, pipe):
    for line in pipe:
        print(f"[{name}] {line.rstrip()}", flush=True)
    pipe.close()


def start(name, command, directory):
    process = subprocess.Popen(command, cwd=directory, start_new_session=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"}, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    threading.Thread(target=stream, args=(name, process.stdout), daemon=True).start()
    return process


def stop(children):
    for process in children.values():
        # Each child owns a process group, including Vite/Django reload children.
        try:
            os.killpg(process.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 8
    for process in children.values():
        try:
            process.wait(timeout=max(0.01, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for process in children.values():
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def supervise(commands):
    children = {}
    try:
        for name, (command, directory) in commands.items():
            children[name] = start(name, command, directory)
        print("Open http://127.0.0.1:5173/ once Vite is ready. Ctrl+C stops all three processes.", flush=True)
        worker_started = time.monotonic()
        worker_restarts = 0
        restart_at = None
        while True:
            for name in ("frontend", "backend"):
                if children[name].poll() is not None:
                    raise RuntimeError(f"{name} exited. Stopping this startup's remaining processes.")
            now = time.monotonic()
            if children["worker"].poll() is None:
                if now - worker_started >= 30:
                    worker_restarts = 0
            elif restart_at is None:
                delay = min(2 ** min(worker_restarts, 5), 30)
                worker_restarts += 1
                restart_at = now + delay
                print(f"[worker] Process exited; restarting in {delay}s. Failed or interrupted requests will not be repeated.", flush=True)
            elif now >= restart_at:
                command, directory = commands['worker']
                try:
                    children['worker'] = start('worker', command, directory)
                    worker_started = now
                    restart_at = None
                    print('[worker] Process restarted.', flush=True)
                except OSError:
                    restart_at = now + 30
                    print('[worker] Could not start process; trying again in 30s.', flush=True)
            time.sleep(0.25)
    finally:
        stop(children)


def main():
    def interrupt(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    try:
        backend_port = int(os.environ.get("SCREENING_BACKEND_PORT", "8001"))
        if not 1 <= backend_port <= 65535:
            raise ValueError("SCREENING_BACKEND_PORT must be a valid port number.")
        check_ports((5173, backend_port))
        backend = ROOT / "backend"
        subprocess.run([sys.executable, "manage.py", "migrate", "--check"], cwd=backend, check=True)
        # Refuse a second worker before starting any servers; never take over another process.
        subprocess.run([sys.executable, "manage.py", "shell", "-c",
                        "from screening.worker import worker_running; import sys; sys.exit('A worker is already running. Stop it before make dev.') if worker_running() else None"],
                       cwd=backend, check=True, stdout=subprocess.DEVNULL)
        supervise({
            "backend": ([sys.executable, "manage.py", "runserver", f"127.0.0.1:{backend_port}"], backend),
            "frontend": (["npm", "run", "dev"], ROOT / "frontend"),
            "worker": ([sys.executable, "manage.py", "run_worker", "--wait-for-key"], backend),
        })
    except KeyboardInterrupt:
        print("Local app stopped.")
        return 0
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Startup failed: {exc}\nIf migrations are pending, run make migrate first.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
