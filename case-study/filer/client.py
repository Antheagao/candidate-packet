"""
HMAC-signed HTTP transmission client with polling.

Implements the protocol in §10 and §11 of the specification:
  - POST /v3/manifests with HMAC-SHA256 authentication headers
  - Poll GET /v3/acks/{receiptId} until ACCEPTED or REJECTED

HMAC canonical string (§10.3):
    CHCAv3\n
    {HTTP_METHOD}\n
    {path}\n
    {unix_timestamp_integer}\n
    {lowercase_hex_sha256_of_body}
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any

import requests

from filer import config


def _build_hmac_headers(method: str, path: str, body: bytes) -> dict[str, str]:
    """
    Compute the three X-Crescent-* headers for one request.

    A fresh timestamp is computed each call so polling requests always carry
    a current timestamp — the Authority enforces a ±300s window (§10.4).
    """
    timestamp = str(int(time.time()))
    body_digest = hashlib.sha256(body).hexdigest()

    canonical = "\n".join(["CHCAv3", method, path, timestamp, body_digest])
    secret = config.HMAC_SECRET.encode("utf-8")
    signature = hmac.new(secret, canonical.encode("utf-8"), hashlib.sha256).hexdigest()

    return {
        "X-Crescent-FilerId": config.FILER_ID,
        "X-Crescent-Timestamp": timestamp,
        "X-Crescent-Signature": signature,
    }


def submit(manifest: dict[str, Any]) -> dict[str, Any]:
    """
    Serialize, sign, POST, then poll for the final acknowledgment.

    Returns a dict with keys:
        outcome     : 'accepted' | 'rejected_by_authority' | 'error'
        receipt_id  : str | None
        manifest_id : str | None
        errors      : list of {code, message} dicts (authority errors)
        raw_ack     : the final ack body dict
    """
    body_bytes = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    post_path = config.SUBMIT_PATH
    url = config.BASE_URL + post_path

    headers = _build_hmac_headers("POST", post_path, body_bytes)
    headers["Content-Type"] = "application/json"

    try:
        resp = requests.post(url, data=body_bytes, headers=headers, timeout=30)
    except requests.RequestException as exc:
        return _error(str(exc))

    if resp.status_code == 401:
        body = _safe_json(resp)
        return _error(f"HTTP 401 from authority: {body.get('error', resp.text)}")

    if resp.status_code == 409:
        body = _safe_json(resp)
        return _error(f"Duplicate manifestId rejected (M-104): {body}")

    if resp.status_code != 202:
        return _error(f"Unexpected HTTP {resp.status_code}: {resp.text[:300]}")

    received = _safe_json(resp)
    receipt_id = received.get("receiptId")
    manifest_id = received.get("manifestId")

    if not receipt_id:
        return _error("Authority returned 202 but no receiptId in body")

    # Poll for final acknowledgment
    return _poll(receipt_id, manifest_id)


def _poll(receipt_id: str, manifest_id: str | None) -> dict[str, Any]:
    ack_path = config.ACK_PATH_PREFIX + receipt_id
    url = config.BASE_URL + ack_path
    deadline = time.time() + config.POLL_TIMEOUT_SECONDS

    while time.time() < deadline:
        headers = _build_hmac_headers("GET", ack_path, b"")

        try:
            resp = requests.get(url, headers=headers, timeout=30)
        except requests.RequestException as exc:
            return _error(f"Poll request failed: {exc}")

        if resp.status_code == 401:
            body = _safe_json(resp)
            return _error(f"Poll HTTP 401: {body.get('error', resp.text)}")

        if resp.status_code != 200:
            return _error(f"Poll unexpected HTTP {resp.status_code}: {resp.text[:300]}")

        ack = _safe_json(resp)
        status = ack.get("status")

        if status == "PENDING":
            time.sleep(config.POLL_INTERVAL_SECONDS)
            continue

        if status == "ACCEPTED":
            return {
                "outcome": "accepted",
                "receipt_id": receipt_id,
                "manifest_id": manifest_id,
                "errors": [],
                "raw_ack": ack,
            }

        if status == "REJECTED":
            return {
                "outcome": "rejected_by_authority",
                "receipt_id": receipt_id,
                "manifest_id": manifest_id,
                "errors": ack.get("errors", []),
                "raw_ack": ack,
            }

        return _error(f"Unrecognized ack status '{status}'")

    return _error(f"Poll timeout after {config.POLL_TIMEOUT_SECONDS}s — authority did not return terminal state")


def _safe_json(resp: requests.Response) -> dict:
    try:
        return resp.json()
    except Exception:
        return {}


def _error(message: str) -> dict[str, Any]:
    return {
        "outcome": "error",
        "receipt_id": None,
        "manifest_id": None,
        "errors": [{"code": "CLIENT_ERROR", "message": message}],
        "raw_ack": {},
    }
