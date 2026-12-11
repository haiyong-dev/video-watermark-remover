import os

MAX_MEDIA_MB = max(10, int(os.environ.get("MAX_MEDIA_MB", "50")))
MAX_BYTES = MAX_MEDIA_MB * 1024 * 1024
