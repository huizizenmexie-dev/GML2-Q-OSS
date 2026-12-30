"""Canonical evidence keys for strict, JSON-only protocols."""
import json
from hashlib import sha256


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return sha256(canonical(value)).hexdigest()
