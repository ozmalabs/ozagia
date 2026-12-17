"""Operator-defined launch profiles. The catalog contains identifiers, never credentials."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

SCHEMA = "ozagia.inference_profiles.v1"
MAX_BYTES = 32_768
PROFILE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,47}")
MODEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./:+@-]{0,199}")
MODEL_ROLES = ("planner", "reviewer", "worker")


def load_profiles(path: Path) -> dict[str, dict[str, Any]]:
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Inference profile catalog exceeds 32 KiB.")
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Inference profile catalog must be valid JSON.") from exc
    if (not isinstance(doc, dict) or set(doc) != {"schema", "profiles"} or doc["schema"] != SCHEMA
            or not isinstance(doc["profiles"], list) or not 1 <= len(doc["profiles"]) <= 32):
        raise ValueError("Inference profile catalog must contain 1–32 profiles with the v1 schema.")
    profiles = {}
    for row in doc["profiles"]:
        profile = validate_profile(row)
        if profile["id"] in profiles:
            raise ValueError("Duplicate inference profile ID.")
        profiles[profile["id"]] = profile
    return profiles


def validate_profile(row: Any) -> dict[str, Any]:
    if not isinstance(row, dict) or set(row) != {"id", "label", "model"}:
        raise ValueError("Each inference profile needs an id, label and model.")
    id_, label, model = row["id"], row["label"], row["model"]
    if (not isinstance(id_, str) or not PROFILE_ID.fullmatch(id_)
            or not isinstance(label, str) or not label.strip() or len(label) > 100 or not label.isprintable()
            or (model is not None and (not isinstance(model, str) or not MODEL.fullmatch(model)))):
        raise ValueError("Invalid inference profile; use a provider/model identifier or null.")
    revision = hashlib.sha256(json.dumps({"id": id_, "model": model}, sort_keys=True).encode()).hexdigest()
    return {**row, "revision": revision}
