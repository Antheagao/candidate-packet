"""
JSON Schema validation layer.

Loads the canonical schema from schema/manifest.schema.json once at import
time and exposes a validate() function that returns structured errors.

The mock server performs the same schema check; running it here lets us
classify failures as 'rejected_by_schema' without incurring a network round
trip for obviously invalid manifests.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

_SCHEMA_PATH = (
    pathlib.Path(__file__).parent.parent / "schema" / "manifest.schema.json"
)

with _SCHEMA_PATH.open() as _f:
    _SCHEMA = json.load(_f)

_VALIDATOR = Draft202012Validator(_SCHEMA)


def validate(manifest: dict[str, Any]) -> list[dict[str, str]]:
    """
    Validate *manifest* against the JSON Schema.

    Returns a list of error dicts with keys 'code' and 'message'.
    An empty list means the manifest is schema-valid.
    """
    errors: list[dict[str, str]] = []
    for err in _VALIDATOR.iter_errors(manifest):
        path = (
            "/" + "/".join(str(p) for p in err.absolute_path)
            if err.absolute_path
            else "/"
        )
        msg = err.message
        if "Additional properties" in msg:
            code = "M-103"
        elif "is a required property" in msg:
            code = "R-602"
        elif (
            "is not one of" in msg
            or "is not valid under any of" in msg
            or "does not match" in msg
            or "is not valid" in msg
        ):
            code = "M-102"
        else:
            code = "M-102"
        errors.append({"code": code, "message": f"{path}: {msg[:300]}"})

    return errors
