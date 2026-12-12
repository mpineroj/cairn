"""Laptop development settings. Production sharing is configured in Phase 7."""
import os
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_DIR = Path(os.environ.get("SCREENING_DATA_DIR", BASE_DIR.parent / ".local"))
LOCAL_DIR.mkdir(exist_ok=True)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "phase-one-local-development-only")
DEBUG = True
# This settings module is only for laptop development. Disable before sharing.
DEV_AUTO_LOGIN = os.environ.get("SCREENING_DEV_AUTO_LOGIN", "1") == "1"
LOCAL_KEY_SETUP_ENABLED = os.environ.get("SCREENING_LOCAL_KEY_SETUP", "1") == "1"
FAKE_PROVIDER_ENABLED = os.environ.get("SCREENING_FAKE_PROVIDER_ENABLED", "1") == "1"
SCREENING_PROVIDER = os.environ.get("SCREENING_PROVIDER", "openai")
SCREENING_MODEL = os.environ.get("SCREENING_MODEL", "gpt-6-sol")
SCREENING_REASONING_EFFORT = os.environ.get("SCREENING_REASONING_EFFORT", "low")
SCREENING_MAX_OUTPUT_TOKENS = os.environ.get("SCREENING_MAX_OUTPUT_TOKENS", "4096")
SCREENING_TIMEOUT_SECONDS = os.environ.get("SCREENING_TIMEOUT_SECONDS", "120")
SCREENING_SIGNAL_TIMEOUT_SECONDS = os.environ.get("SCREENING_SIGNAL_TIMEOUT_SECONDS", "300")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
# Append-only study log of provider calls and state-changing requests (screening/study_log.py).
STUDY_LOGGING = os.environ.get("SCREENING_STUDY_LOGGING", "1") == "1"


def _app_version():
    """The code version stamped on every study log row; set SCREENING_APP_VERSION where Git is unavailable."""
    if os.environ.get("SCREENING_APP_VERSION"):
        return os.environ["SCREENING_APP_VERSION"][:80]
    try:
        git = lambda *args: subprocess.run(["git", *args], cwd=BASE_DIR, capture_output=True, text=True, timeout=5).stdout.strip()
        sha = git("rev-parse", "--short=12", "HEAD")
        return (sha + ("-dirty" if git("status", "--porcelain", "--untracked-files=no") else "")) if sha else ""
    except (OSError, subprocess.SubprocessError):
        return ""


APP_VERSION = _app_version()
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "screening.apps.ScreeningConfig"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "screening.study_log.StudyLogMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
# Serialize short write transactions before reading, so overlapping retries wait
# instead of both reading stale state and then failing to upgrade a SQLite lock.
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": LOCAL_DIR / "screening-workspaces.sqlite3", "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"}}}
SESSION_COOKIE_NAME = "screening_dev_session"
CSRF_COOKIE_NAME = "screening_dev_csrf"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "screening.views.csrf_failure"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
FRONTEND_URL = os.environ.get("SCREENING_FRONTEND_URL", "http://127.0.0.1:5173/")
CSRF_TRUSTED_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
]
