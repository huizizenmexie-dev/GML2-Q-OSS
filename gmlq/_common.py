"""Isolated canonical evidence helpers extracted from the common engineering module."""
import json
import hashlib

class InvariantError(ValueError):
    pass

def check(ok, message):
    if not ok:
        raise InvariantError(message)

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()

def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()
