"""Single-instance hosted research sandbox; all private state lives on its disk."""
import hashlib
from .settings import *
from django.core.exceptions import ImproperlyConfigured

DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if len(SECRET_KEY) < 32:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY to a random secret of at least 32 characters.")
# Render generates a 256-bit base64 secret; derive a stable 64-character Django key.
SECRET_KEY = hashlib.sha256(SECRET_KEY.encode()).hexdigest()
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")).split(",") if h.strip()]
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Set DJANGO_ALLOWED_HOSTS to the public hostname, without a wildcard.")
CSRF_TRUSTED_ORIGINS = ["https://" + host for host in ALLOWED_HOSTS]
# Render terminates TLS and supplies this header to the application process.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_NAME = "screening_session"
CSRF_COOKIE_NAME = "screening_csrf"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7
DEV_AUTO_LOGIN = False
LOCAL_KEY_SETUP_ENABLED = False
FAKE_PROVIDER_ENABLED = False
SCREENING_PROVIDER = "openai"
# Disable detailed research-event capture for public visitors; normal saved work remains.
STUDY_LOGGING = False
PUBLIC_SANDBOX = True
PUBLIC_GUEST_ACCESS = os.environ.get("SCREENING_GUEST_ACCESS", "0") == "1"
# Durable request limits complement provider billing controls; they are not dollar caps.
PUBLIC_USER_CALL_LIMIT = int(os.environ.get("SCREENING_USER_CALL_LIMIT", "25"))
PUBLIC_DAILY_CALL_LIMIT = int(os.environ.get("SCREENING_DAILY_CALL_LIMIT", "100"))
PUBLIC_TOTAL_CALL_LIMIT = int(os.environ.get("SCREENING_TOTAL_CALL_LIMIT", "500"))
PUBLIC_ACCOUNT_LIMIT = int(os.environ.get("SCREENING_ACCOUNT_LIMIT", "100"))
PUBLIC_INPUT_BYTES = 120000
PUBLIC_OUTPUT_TOKENS = 4096
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
ROOT_URLCONF = "config.public_urls"
STATIC_URL = "/assets/"
STATIC_ROOT = BASE_DIR.parent / "frontend" / "dist" / "assets"
WHITENOISE_ROOT = BASE_DIR.parent / "frontend" / "dist"
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
MIDDLEWARE.append("screening.public_demo.PublicRequestLimits")
