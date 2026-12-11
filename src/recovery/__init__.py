"""Offline, synthetic-only restore verification; never a recovery service.

`verify_restore` checks a restored set of in-memory fixtures against a backup
manifest: byte hashes, reference integrity, and withdrawn items. It restores
nothing, reads no storage, sets no recovery objective and does not decide
whether traffic may switch. `ready_to_resume` is only a fail-closed gate on
supplied results. A pass is not operational evidence.
"""
import hashlib
import re

_SYNTHETIC = re.compile(r"urn:pya:synthetic:[a-z0-9][a-z0-9:._-]*\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
MAX_ENTRIES = 1024


class RecoveryError(ValueError):
    """Malformed input. Messages never repeat input values."""


def _synthetic(value):
    return type(value) is str and len(value) <= 256 and _SYNTHETIC.fullmatch(value) is not None


def _check_manifest(manifest):
    if type(manifest) is not dict or set(manifest) != {"entries"}:
        raise RecoveryError("Manifest must hold only an entries list")
    entries = manifest["entries"]
    if type(entries) is not list or not entries or len(entries) > MAX_ENTRIES:
        raise RecoveryError("Manifest entries must be a bounded non-empty list")
    seen = set()
    for entry in entries:
        if type(entry) is not dict or set(entry) != {"id", "sha256", "refs"}:
            raise RecoveryError("Manifest entry has wrong fields")
        if not _synthetic(entry["id"]) or entry["id"] in seen:
            raise RecoveryError("Manifest entry identity is invalid or duplicated")
        if type(entry["sha256"]) is not str or _SHA256.fullmatch(entry["sha256"]) is None:
            raise RecoveryError("Manifest hash is invalid")
        refs = entry["refs"]
        if type(refs) is not list or not all(_synthetic(r) for r in refs):
            raise RecoveryError("Manifest references are invalid")
        seen.add(entry["id"])
    return entries


def verify_restore(manifest, restored, withdrawn):
    """Return sorted problem codes. An empty list means the checks passed.

    manifest:  {"entries": [{"id", "sha256", "refs"}]}
    restored:  {id: bytes} as found after a restore
    withdrawn: collection of ids that current decisions say must not be served
    """
    entries = _check_manifest(manifest)
    if type(restored) is not dict or not all(_synthetic(k) and type(v) is bytes
                                              for k, v in restored.items()):
        raise RecoveryError("Restored set must map synthetic ids to bytes")
    if not isinstance(withdrawn, (set, frozenset, tuple, list)) or not all(_synthetic(w) for w in withdrawn):
        raise RecoveryError("Withdrawn ids must be a collection of synthetic ids")
    problems = set()
    ids = {e["id"] for e in entries}
    for entry in entries:
        data = restored.get(entry["id"])
        if data is None:
            problems.add("missing_object")
        elif hashlib.sha256(data).hexdigest() != entry["sha256"]:
            problems.add("hash_mismatch")
        if any(ref not in ids for ref in entry["refs"]):
            problems.add("dangling_reference")
        if entry["id"] in withdrawn and entry["id"] in restored:
            problems.add("withdrawn_item_restored")
    if set(restored) - ids:
        problems.add("unexpected_object")
    return sorted(problems)


def ready_to_resume(problems, rights_reconciled, withdrawals_applied):
    """Fail closed. Both reconciliation flags must be exactly True, with no problems."""
    return problems == [] and rights_reconciled is True and withdrawals_applied is True
