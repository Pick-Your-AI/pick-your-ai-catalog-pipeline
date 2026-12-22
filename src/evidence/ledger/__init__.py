"""Bounded, synthetic-only CP-06.01 field-level claim provenance ledger.

The ledger links each release field to its claim, each claim to one source
observation or to a versioned transformation of other claims, and each
observation to a source, a capture time and a content digest.

This module performs no I/O, no source retrieval, no rights decision, no
confidence assessment and no review. Every output is synthetic, not
publication eligible and not rights cleared. Error messages are fixed text and
never contain submitted values.
"""
from __future__ import annotations

import copy
from datetime import datetime
import json
from pathlib import Path

from jsonschema import Draft202012Validator

_SCHEMAS = Path(__file__).resolve().parents[3] / "schemas"
MAX_OBSERVATIONS = 256
MAX_CLAIMS = 512
MAX_RELEASE_FIELDS = 256
MAX_DEPTH = 16
_TOP_KEYS = {"schema_version", "synthetic", "observations", "claims", "release_fields"}
_RELEASE_KEYS = {"release_id", "record_id", "path", "claim_id"}
_CLASS_FOR_KIND = {
    "vendor_claim": {"Vendor claim"},
    "reproduced_observation": {"Independent measurement"},
    "copied_fact": {"Primary documentation", "Independent measurement"},
}


class LedgerError(ValueError):
    """Fixed diagnostics only: never embed untrusted data or schema paths."""


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((_SCHEMAS / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


# Built once at import: load() never touches the file system.
_OBSERVATION_VALIDATOR = _validator("observation.schema.json")
_CLAIM_VALIDATOR = _validator("claim.schema.json")
_RELEASE_ID_VALIDATOR = Draft202012Validator(
    _CLAIM_VALIDATOR.schema["$defs"]["identifier"]
)


def _valid_time(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _fail(message: str):
    raise LedgerError(message) from None


def _check_shape(payload) -> None:
    if type(payload) is not dict or set(payload) != _TOP_KEYS:
        _fail("invalid synthetic ledger shape")
    if payload["schema_version"] != "0.1-draft" or payload["synthetic"] is not True:
        _fail("ledger must be a synthetic 0.1-draft bundle")
    limits = (("observations", MAX_OBSERVATIONS), ("claims", MAX_CLAIMS),
              ("release_fields", MAX_RELEASE_FIELDS))
    for key, limit in limits:
        if type(payload[key]) is not list or len(payload[key]) > limit:
            _fail("ledger section is not a bounded list")


def _index(items, key, validator, kind):
    result = {}
    for item in items:
        if not validator.is_valid(item):
            _fail(f"invalid synthetic {kind}")
        if item[key] in result:
            _fail(f"duplicate synthetic {kind} identity")
        result[item[key]] = item
    return result


class Ledger:
    """A validated, read-only view of one synthetic provenance bundle."""

    def __init__(self, payload: dict):
        _check_shape(payload)
        payload = copy.deepcopy(payload)
        self._observations = _index(payload["observations"], "observation_id",
                                    _OBSERVATION_VALIDATOR, "observation")
        for observation in self._observations.values():
            if not _valid_time(observation["captured_at"]):
                _fail("invalid observation capture time")
        self._claims = _index(payload["claims"], "claim_id",
                              _CLAIM_VALIDATOR, "claim")
        for claim in self._claims.values():
            self._check_basis(claim)
        checked: dict[str, int] = {}
        for claim_id in self._claims:
            self._depth(claim_id, (), checked)
        for claim in self._claims.values():
            if (claim["basis"]["reference_kind"] == "calculation"
                    and claim["evidence_class"] == "Independent measurement"
                    and len(self._leaf_observations(claim["claim_id"])) < 2):
                _fail("independent measurement needs two distinct observations")
        self._fields: dict[tuple[str, str], list[str]] = {}
        for claim in self._claims.values():
            self._fields.setdefault((claim["record_id"], claim["path"]), []).append(claim["claim_id"])
        self._release = {}
        for row in payload["release_fields"]:
            if (type(row) is not dict or set(row) != _RELEASE_KEYS
                    or any(type(v) is not str for v in row.values())
                    or not _RELEASE_ID_VALIDATOR.is_valid(row["release_id"])):
                _fail("invalid synthetic release field")
            claim = self._claims.get(row["claim_id"])
            if claim is None:
                _fail("release field references a missing claim")
            if (claim["record_id"], claim["path"]) != (row["record_id"], row["path"]):
                _fail("release field does not match its claim record and path")
            key = (row["release_id"], row["record_id"], row["path"])
            if key in self._release:
                _fail("duplicate release field")
            self._release[key] = row["claim_id"]

    def _check_basis(self, claim: dict) -> None:
        basis = claim["basis"]
        kind = basis["reference_kind"]
        if kind != "calculation":
            observation = self._observations.get(basis["observation_id"])
            if observation is None:
                _fail("claim references a missing observation")
            if observation["source"]["source_id"] != basis["source_id"]:
                _fail("claim names the wrong source for its observation")
            if observation["content_sha256"] != basis["content_sha256"]:
                _fail("claim content digest does not match its observation")
            if claim["evidence_class"] not in _CLASS_FOR_KIND[kind]:
                _fail("claim evidence class does not match its reference kind")
            if claim["evidence_class"] != observation["evidence_class"]:
                _fail("claim evidence class does not match its observation")
            return
        inputs = []
        for input_id in basis["input_claim_ids"]:
            if input_id == claim["claim_id"]:
                _fail("calculation references itself")
            if input_id not in self._claims:
                _fail("calculation references a missing input claim")
            inputs.append(self._claims[input_id])
        if claim["value_type"] != "unknown" and any(i["value_type"] == "unknown" for i in inputs):
            _fail("calculation with an unknown input must stay unknown")
        input_classes = {i["evidence_class"] for i in inputs}
        if claim["evidence_class"] != "Estimate" and input_classes != {claim["evidence_class"]}:
            _fail("calculation cannot raise or mix evidence classes")

    def _leaf_observations(self, claim_id: str) -> set[str]:
        """Return the distinct leaf observation IDs behind a claim (graph is acyclic and bounded)."""
        leaves: set[str] = set()
        seen: set[str] = set()
        pending = [claim_id]
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            basis = self._claims[current]["basis"]
            if basis["reference_kind"] == "calculation":
                pending.extend(basis["input_claim_ids"])
            else:
                leaves.add(basis["observation_id"])
        return leaves

    def _depth(self, claim_id: str, path: tuple, checked: dict) -> int:
        """Return lineage height; reject cycles and lineages over MAX_DEPTH."""
        if claim_id in checked:
            if len(path) + checked[claim_id] > MAX_DEPTH:
                _fail("calculation lineage is too deep")
            return checked[claim_id]
        if claim_id in path:
            _fail("calculation lineage contains a cycle")
        # A direct observation at MAX_DEPTH adds no further calculation step.
        if len(path) > MAX_DEPTH:
            _fail("calculation lineage is too deep")
        height = 0
        basis = self._claims[claim_id]["basis"]
        if basis["reference_kind"] == "calculation":
            for input_id in basis["input_claim_ids"]:
                height = max(height, 1 + self._depth(input_id, path + (claim_id,), checked))
        if len(path) + height > MAX_DEPTH:
            _fail("calculation lineage is too deep")
        checked[claim_id] = height
        return height

    def claims_for(self, record_id: str, path: str) -> list[dict]:
        """Return every claim for one field. Disagreement is kept, not merged."""
        return [copy.deepcopy(self._claims[c]) for c in self._fields.get((record_id, path), [])]

    def trace(self, release_id: str, record_id: str, path: str) -> dict:
        """Resolve one release field to its complete synthetic evidence chain."""
        claim_id = self._release.get((release_id, record_id, path))
        if claim_id is None:
            _fail("release field is not in the ledger")
        claim = self._claims[claim_id]
        observations: dict[str, dict] = {}
        transformations: list[dict] = []
        reviews: dict[str, dict] = {}
        pending = [claim_id]
        while pending:
            current_id = pending.pop(0)
            if current_id in reviews:
                continue
            current = self._claims[current_id]
            reviews[current_id] = copy.deepcopy(current["review"])
            basis = current["basis"]
            if basis["reference_kind"] == "calculation":
                transformations.append({"claim_id": current_id, "rule_id": basis["rule_id"],
                                        "rule_version": basis["rule_version"],
                                        "input_claim_ids": list(basis["input_claim_ids"]),
                                        "evidence_class": current["evidence_class"]})
                pending.extend(basis["input_claim_ids"])
            else:
                observation = self._observations[basis["observation_id"]]
                observations[observation["observation_id"]] = {
                    "observation_id": observation["observation_id"],
                    "reference_kind": basis["reference_kind"],
                    "source": copy.deepcopy(observation["source"]),
                    "content_sha256": observation["content_sha256"],
                    "captured_at": observation["captured_at"],
                    "evidence_class": observation["evidence_class"],
                    "storage": copy.deepcopy(observation["storage"]),
                    "source_use_decision_id": observation["source_use_decision_id"],
                }
        rights = ("unknown" if any(o["source_use_decision_id"] is None for o in observations.values())
                  else "synthetic_decision_referenced")
        result = {
            "schema_version": "0.1-draft",
            "synthetic": True,
            "publication_eligible": False,
            "rights_cleared": False,
            "rights_status": rights,
            "confidence": "not_assessed",
            "release_id": release_id,
            "record_id": record_id,
            "path": path,
            "claim_id": claim_id,
            "value_type": claim["value_type"],
            "evidence_class": claim["evidence_class"],
            "reference_kind": claim["basis"]["reference_kind"],
            "conditions": list(claim["conditions"]),
            "observations": [observations[k] for k in sorted(observations)],
            "transformations": transformations,
            "reviews": reviews,
            "conflicting_claim_ids": sorted(c for c in self._fields[(record_id, path)] if c != claim_id),
        }
        for key in ("value", "unknown_reason", "unit"):
            if key in claim:
                result[key] = claim[key]
        return result

    def trace_release(self, release_id: str) -> list[dict]:
        """Resolve every field of one release; an empty release is an error."""
        keys = sorted(k for k in self._release if k[0] == release_id)
        if not keys:
            _fail("release is not in the ledger")
        return [self.trace(*key) for key in keys]


def load(payload: dict) -> Ledger:
    """Validate a synthetic bundle and return a ledger, or raise LedgerError."""
    return Ledger(payload)
