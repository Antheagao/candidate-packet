"""
Filer configuration constants for the Crescent Harbor Direct Filer.

All values here are case-study-specific. In production these would come
from environment variables or a secrets manager.
"""

import os

FILER_ID = os.environ.get("FILER_ID", "CHC100001")
HMAC_SECRET = os.environ.get(
    "HMAC_SECRET",
    "case-study-shared-secret-do-not-use-in-production-zX4qP9rL",
)
LEGAL_NAME = os.environ.get("LEGAL_NAME", "GreenGrowth Logistics Inc.")
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "filings@greengrowth.example")

BASE_URL = os.environ.get("CUSTOMS_BASE_URL", "http://localhost:8080")
SUBMIT_PATH = "/v3/manifests"
ACK_PATH_PREFIX = "/v3/acks/"

SIGNER_NAME = os.environ.get("SIGNER_NAME", "Automated Filing System")
SIGNER_TITLE = os.environ.get("SIGNER_TITLE", "Direct Filer Agent")

# Poll interval and timeout per §11.3 (PENDING guaranteed terminal within 30s;
# treat >60s as authority error).
POLL_INTERVAL_SECONDS = 2
POLL_TIMEOUT_SECONDS = 60
