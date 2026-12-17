"""CP-03.03 field-level publication projection and notice checks (synthetic only).

``project`` builds the permitted subset of one record for one release channel.
It asks the injected ``decide`` callable about each field on its own, with that
field's own sources, once for each operation the channel maps to. Every
operation must be allowed. A shared provenance list never clears another field.
``decide(request) -> object with .allowed, .reasons, .decision_refs, .notice_ids``
fits the CP-03.01 evaluator (draft PR #135, not merged) through
``functools.partial(evaluate, registry)``. ``CHANNEL_OPERATION`` uses that
evaluator's operation names. This module does not import it.

Rules:
- A field that is not allowed for the channel is withheld, not published.
- A derived field also needs every input field it lists to be published.
- A field is withheld unless each notice its decisions require is known and has
  credit, link, license and change indication. Notices are never invented.
- A mandatory field that is withheld rejects the whole record.
- ``verify_notices`` checks that a compressed, cached or translated artifact
  still carries every required notice. A translation may change only the
  change-indication text, and must still state a change.

Synthetic only. No real publication, right or notice is established here.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import gzip
import json
import re
from urllib.parse import urlsplit

# Draft mapping of release channel to source-use operations. Each value uses
# only the OPERATIONS vocabulary of the CP-03.01 evaluator
# (src/policy/source_use.py in draft PR #135, not merged yet). It does not use
# the legacy operation list of schemas/v0.1/source-use-decision.schema.json;
# that evaluator denies any operation outside its own list.
# A field is published for a channel only if EVERY listed operation is
# allowed (fail closed). The owner must confirm this mapping. [gap] It is not
# an accepted rule.
CHANNEL_OPERATION = {
    "public_web_display": ("commercial_display",),
    "browser_bundled_json": ("commercial_display", "redistribute"),
    "downloadable_export": ("export", "redistribute"),
    "api_delivery": ("export", "redistribute"),
}
NOTICE_KEYS = ("credit", "link", "license", "change_indication")
FIELD_KEYS = {"path", "value", "sources", "derived_from", "mandatory"}
RECORD_KEYS = {"record_id", "product_id", "fields"}
_UTC = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")


class ProjectionError(ValueError):
    """The whole record is rejected. The message is a fixed code."""


def _non_empty_text(value):
    return type(value) is str and bool(value.strip())


def _check_as_of(as_of):
    if type(as_of) is not str or not _UTC.fullmatch(as_of):
        raise ProjectionError("as_of_invalid")
    try:
        datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    except ValueError:
        raise ProjectionError("as_of_invalid") from None


def _shape(record):
    if type(record) is not dict or set(record) != RECORD_KEYS or type(record["fields"]) is not list:
        raise ProjectionError("record_shape_invalid")
    if not _non_empty_text(record["record_id"]) or not _non_empty_text(record["product_id"]):
        raise ProjectionError("record_shape_invalid")
    paths = []
    for f in record["fields"]:
        if type(f) is not dict or set(f) != FIELD_KEYS or not _non_empty_text(f["path"]):
            raise ProjectionError("record_shape_invalid")
        if type(f["mandatory"]) is not bool or type(f["sources"]) is not list \
                or type(f["derived_from"]) is not list:
            raise ProjectionError("record_shape_invalid")
        if any(not _non_empty_text(d) for d in f["derived_from"]):
            raise ProjectionError("derived_from_invalid")
        paths.append(f["path"])
    if len(paths) != len(set(paths)):
        raise ProjectionError("duplicate_field_path")
    for f in record["fields"]:
        if not set(f["derived_from"]) <= set(paths) or f["path"] in f["derived_from"]:
            raise ProjectionError("derived_from_invalid")


def _json_value(value):
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        raise ProjectionError("value_not_json") from None


# Must equal the "link" pattern in schemas/publication-projection.schema.json
# (a test pins the two together) so project() never emits a link its schema rejects.
LINK_PATTERN = r"^https://(?:[^/@\s?#]+@)?(?:\[[^\]\s]+\]|[^/:@\s?#]+)(?::[0-9]+)?(?:[/?#][^\s]*)?$(?![\s\S])"
_LINK_RE = re.compile(LINK_PATTERN)


def _https_link_ok(value):
    if type(value) is not str or not value.startswith("https://") or any(ch.isspace() for ch in value):
        return False
    if not _LINK_RE.search(value):
        return False
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.hostname)


def _notice_ok(notice):
    return (type(notice) is dict
            and all(_non_empty_text(notice.get(k)) for k in NOTICE_KEYS)
            and _https_link_ok(notice["link"]))


def project(record, channel, as_of, notices, decide):
    """Return a projection dict for ``channel``. Raise ProjectionError to reject the record.

    ``notices`` maps (decision_id, notice_id) to a dict with credit, link,
    license and change_indication.
    """
    if type(channel) is not str or channel not in CHANNEL_OPERATION:
        raise ProjectionError("channel_unknown")
    _check_as_of(as_of)
    if not isinstance(notices, Mapping):
        raise ProjectionError("notices_invalid")
    _shape(record)
    operations = CHANNEL_OPERATION[channel]
    verdicts = {}
    for f in record["fields"]:
        _json_value(f["value"])
        verdicts[f["path"]] = []
        for operation in operations:
            request = {"product_id": record["product_id"], "operation": operation, "as_of": as_of,
                       "production": False,
                       "fields": [{"path": f["path"], "sources": f["sources"]}]}
            try:
                verdicts[f["path"]].append(decide(request))
            except Exception:
                verdicts[f["path"]].append(None)

    fields, withheld, used_notices = [], [], {}

    def withhold(path, *reasons):
        withheld.append({"path": path, "reasons": list(reasons)})

    # Inputs first, so a derived field can see its inputs' state. Repeat until stable.
    pending = list(record["fields"])
    results = {}
    for _ in range(len(pending) + 1):
        progressed = False
        for f in list(pending):
            if any(p not in results for p in f["derived_from"]):
                continue
            pending.remove(f)
            progressed = True
            found = verdicts[f["path"]]
            if not found or any(v is None or v.allowed is not True for v in found):
                results[f["path"]] = ("withheld", ["not_permitted_for_channel"])
            elif any(not v.decision_refs for v in found):
                results[f["path"]] = ("withheld", ["no_decision_reference"])
            elif any(results[p][0] != "ok" for p in f["derived_from"]):
                results[f["path"]] = ("withheld", ["derived_input_withheld"])
            else:
                refs = list(dict.fromkeys(tuple(r) for v in found for r in v.decision_refs))
                needed = list(dict.fromkeys(tuple(n) for v in found for n in v.notice_ids))
                if not all(n in notices and _notice_ok(notices[n]) for n in needed):
                    results[f["path"]] = ("withheld", ["required_notice_missing_or_incomplete"])
                else:
                    results[f["path"]] = ("ok", refs, needed)
        if not pending:
            break
        if not progressed:
            raise ProjectionError("derived_from_cycle")

    for f in record["fields"]:
        result = results[f["path"]]
        if result[0] != "ok":
            withhold(f["path"], *result[1])
            if f["mandatory"]:
                raise ProjectionError("mandatory_field_withheld")
            continue
        fields.append({"path": f["path"], "value": f["value"],
                       "decision_refs": [list(r) for r in result[1]]})
        for key in result[2]:
            used_notices[key] = notices[key]
    return {
        "schema_version": "catalog-pipeline-publication-projection-draft-0.1.0",
        "synthetic": True, "channel": channel, "record_id": record["record_id"], "as_of": as_of,
        "fields": fields, "withheld": withheld,
        "notices": [dict(decision_id=k[0], notice_id=k[1], **{n: used_notices[k][n] for n in NOTICE_KEYS})
                    for k in sorted(used_notices)],
    }


def compress(projection):
    return gzip.compress(json.dumps(projection, sort_keys=True).encode("utf-8"), mtime=0)


def decompress(blob):
    return json.loads(gzip.decompress(blob).decode("utf-8"))


def verify_notices(projection, artifact, *, translated=False):
    """Return fixed-text errors. ``artifact`` is the projection after compression, caching or translation."""
    if type(artifact) is not dict or type(artifact.get("notices")) is not list:
        return ["artifact_has_no_notices"]
    have = {}
    for n in artifact["notices"]:
        if type(n) is not dict:
            return ["notice_entry_invalid"]
        dec_id = n.get("decision_id")
        not_id = n.get("notice_id")
        if type(dec_id) is not str or not dec_id or type(not_id) is not str or not not_id:
            return ["notice_entry_invalid"]
        key = (dec_id, not_id)
        if key in have:
            return ["duplicate_notice"]
        have[key] = n
    errors = []
    for want in projection["notices"]:
        got = have.get((want["decision_id"], want["notice_id"]))
        if got is None:
            errors.append("notice_missing")
            continue
        for key in ("credit", "link", "license"):
            if got.get(key) != want[key]:
                errors.append(f"notice_{key}_changed")
        if translated:
            if not _non_empty_text(got.get("change_indication")):
                errors.append("notice_change_indication_missing")
        elif got.get("change_indication") != want["change_indication"]:
            errors.append("notice_change_indication_changed")
    return errors
