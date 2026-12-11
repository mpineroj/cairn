"""Private local credential storage shared by the owner UI and terminal setup."""
import os
import tempfile
from django.conf import settings
from django.views.decorators.debug import sensitive_variables


def key_configured():
    path = settings.LOCAL_DIR / "openai-api-key"
    return path.is_file() and path.stat().st_size > 0


@sensitive_variables()
def save_openai_key(key):
    if not isinstance(key, str):
        raise ValueError("Enter a valid OpenAI API key.")
    key = key.strip()
    if not key.startswith("sk-") or not 10 <= len(key) <= 1024 or any(c.isspace() for c in key):
        raise ValueError("Enter an OpenAI API key beginning with sk- and without spaces.")
    fd, temporary = tempfile.mkstemp(dir=settings.LOCAL_DIR, prefix=".openai-key-")
    try:
        with os.fdopen(fd, "w") as file:
            file.write(key + "\n")
        os.replace(temporary, settings.LOCAL_DIR / "openai-api-key")
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
