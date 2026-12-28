"""Offline directory-record link adapter; proposes builder-kind links, never projects v1 items.

The adapter reads one directory-repository record (datasets, applications or
papers 0.1.0) together with the exact schema bytes it was validated against and
returns a *link report*. A link report names candidate frozen builder v1 kinds,
normalized vocabulary values, recorded link availability and pricing state.

It never emits a v1 ``catalog-item``, never fetches a URL, never applies a
``proposed`` vocabulary rule and always reports ``publication_eligible: false``.
Records whose schema bytes or version differ from the pinned crosswalk are
quarantined instead of being interpreted with a possibly different meaning.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CROSSWALK_PATH = Path(__file__).with_name("crosswalk.json")
REPORT_VERSION = "catalog-pipeline-directory-link-draft-0.1.0"
APPLIED_MATCHES = {"exact", "exact_inverse"}


class DirectoryLinkError(ValueError):
    """Raised for a caller error such as forcing an unsupported builder kind."""


def load_crosswalk(path=CROSSWALK_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _rules(crosswalk, vocabulary):
    return {rule["from"]: rule for rule in crosswalk["vocabularies"][vocabulary]["rules"]}


def map_term(crosswalk, vocabulary, value):
    """Map one source term; only exact rules produce an applied value."""
    rule = _rules(crosswalk, vocabulary).get(value)
    if rule is None:
        return {"from": value, "applied": None, "proposed": None, "match": "unlisted",
                "reason": f"{value!r} is not in the pinned {vocabulary} crosswalk"}
    applied = rule["to"] if rule["match"] in APPLIED_MATCHES else None
    proposed = rule["to"] if rule["match"] == "proposed" else None
    result = {"from": value, "applied": applied, "proposed": proposed, "match": rule["match"]}
    if applied is None:
        result["reason"] = {
            "proposed": "proposed mapping awaits an accepted vocabulary decision",
            "aggregate": "aggregate marker; component values are listed separately",
            "unmapped": "no target value in the frozen vocabulary",
            "conflict": "same spelling, different meaning in the target vocabulary",
        }[rule["match"]]
    return result


def _shape(source, record):
    if source == "datasets":
        return "dataset_record"
    if source == "applications":
        return record.get("entity_type")
    if source == "papers":
        return "scholarly_record"
    if source == "cloud-agents":
        return "agent_platform_record"
    return None


def _schema_gate(crosswalk, source, record, schema_bytes, allow_provisional=False):
    spec = crosswalk["sources"].get(source)
    if spec is None:
        return None, [f"source {source!r} is not in the crosswalk"]
    if spec["producer_status"] == "no_producer_schema":
        return None, [f"source {source!r} publishes no record schema at the pinned commit"]
    if spec["producer_status"] == "provisional_unaccepted" and not allow_provisional:
        return None, [f"source {source!r} has only a provisional, unaccepted producer schema; "
                      "records stay quarantined until the producer and receiving owners accept it"]
    shape = _shape(source, record)
    pinned = next((s for s in spec["schemas"] if s["record_shape"] == shape), None)
    if pinned is None:
        return None, [f"record shape {shape!r} has no pinned schema for {source}"]
    problems = []
    if schema_bytes is None:
        problems.append("schema bytes were not supplied; the record revision cannot be pinned")
    elif hashlib.sha256(schema_bytes).hexdigest() != pinned["sha256"]:
        problems.append(f"{pinned['path']} differs from the pinned sha256; the same version label "
                        "may carry different semantics")
    if record.get("schema_version") != pinned["schema_version"]:
        problems.append(f"schema_version {record.get('schema_version')!r} is not the pinned "
                        f"{pinned['schema_version']!r}")
    return pinned, problems


def _matches(selector, facts):
    return bool(selector) and all(facts.get(key) == value for key, value in selector.items())


def _kind_links(crosswalk, source, facts_list):
    found = []
    for rule in crosswalk["kind_links"]:
        if rule["source"] != source:
            continue
        for facts in facts_list:
            if _matches(rule["selector"], facts):
                found.append({"rule": rule["id"], "subject": facts.get("subject"),
                              "status": rule["status"], "builder_kinds": list(rule["builder_kinds"]),
                              "pipeline_entity_kind": rule["pipeline_entity_kind"]})
    return found


def _missing_required(crosswalk, kinds):
    required = crosswalk["builder_registry"]["required_spec_fields"]
    return {kind: list(required.get(kind, [])) for kind in kinds if required.get(kind)}


def _relation(crosswalk, subject, predicate, target, **provenance):
    term = map_term(crosswalk, "relation", predicate)
    edge = None
    if term["applied"] is not None:
        left, right = (target, subject) if term["match"] == "exact_inverse" else (subject, target)
        edge = {"subject": left, "predicate": term["applied"], "object": right}
    return {"target": target,
            "raw_edge": {"subject": subject, "predicate": predicate, "object": target},
            **provenance, **term, "applied_edge": edge}


def _dataset(crosswalk, record):
    facts = [{"subject": record["record_id"], "kind": record["kind"], "category": record["category"]}]
    if record["kind"] == "benchmark":
        facts = [{"subject": record["record_id"], "kind": "benchmark"}]
    vocabulary = {"modality": [map_term(crosswalk, "modality", m) for m in record["modalities"]]}
    links = [{"url": s["url"], "role": s["role"], "accessed_on": s["accessed_on"],
              "availability": "not_recorded"} for s in record["sources"]]
    access = record["rights"]["access_classification"]
    pricing = {"state": "not_modeled", "billing_class": {
        "applied": "unknown", "reason": f"dataset records carry no price; access classification is {access!r}"}}
    relations = [_relation(crosswalk, record["record_id"], r["predicate"], r["object"],
                           **({"source_id": r["source_id"]} if "source_id" in r else {}))
                 for r in record["relationships"]]
    return facts, vocabulary, links, pricing, relations, []


def _application(crosswalk, record):
    product = record["record_id"]
    claims = record.get("claims", [])
    facts = [{"subject": product, "entity_type": record["entity_type"]}]
    facts += [{"subject": e["id"], "entity_type": e["entity_type"]} for e in record.get("entities", [])]
    facts += [
        {"subject": f'{claim["subject"]["id"]}#{claim["field"]}', "claim_field": claim["field"]}
        for claim in claims
        if claim["value_status"] == "known"
        and claim.get("value")
        and not claim.get("explicit_negative_evidence")
    ]
    vocabulary = {
        "evidence_grade": [map_term(crosswalk, "evidence_grade", g)
                           for g in sorted({c["evidence_grade"] for c in claims})],
        "value_status": [map_term(crosswalk, "value_status", s)
                         for s in sorted({c["value_status"] for c in claims})],
    }
    sources = {s["id"]: s for s in record.get("sources", [])}
    links = [{"url": s["url"], "role": "source", "accessed_on": s["accessed_on"],
              "availability": {"active": "recorded_available", "unavailable": "recorded_unavailable"}
              .get(s["state"], "recorded_not_current"), "source_state": s["state"]} for s in sources.values()]
    known_urls = {s["url"] for s in sources.values()}
    identity_url = (record.get("identity") or {}).get("canonical_url")
    extra = ([("canonical", identity_url)] if identity_url else []) + \
            [(e["entity_type"], e["url"]) for e in record.get("entities", []) if e.get("url")]
    links += [{"url": url, "role": role, "accessed_on": None, "availability": "not_observed"}
              for role, url in extra if url not in known_urls]
    negative = [c["id"] for c in claims if c.get("explicit_negative_evidence")]
    issues = [f"claim {c['id']} has value_status {c['value_status']!r}; its value is not carried forward"
              for c in claims if map_term(crosswalk, "value_status", c["value_status"])["applied"] is None]
    pricing_claims = [c for c in claims if c["fact_type"] == "pricing"]
    pricing = _pricing(crosswalk, pricing_claims)
    relations = []
    for r in record.get("relationships", []):
        evidence = {}
        if "claim_ids" in r:
            if not isinstance(r["claim_ids"], list):
                raise TypeError("relationship claim_ids must be an array")
            evidence["claim_ids"] = r["claim_ids"].copy()
        if "target_entity_type" in r:
            evidence["target_entity_type"] = r["target_entity_type"]
        relations.append(_relation(crosswalk, product, r["relation"], r["target_id"], **evidence))
    return facts, vocabulary, links, pricing, relations, issues + [
        f"claim {cid} records explicit negative evidence for specific locators only" for cid in negative]


def _pricing(crosswalk, pricing_claims):
    if not pricing_claims:
        term = map_term(crosswalk, "billing_class", "no_pricing_claim")
        return {"state": "no_pricing_claim", "billing_class": {
            "applied": term["applied"], "reason": "the record makes no pricing claim; free text is not a price"}}
    offers = []
    for claim in pricing_claims:
        value = claim.get("value") if isinstance(claim.get("value"), dict) else {}
        status = value.get("amount_status")
        key = status
        if status == "known":
            period = value.get("billing_period")
            if period == "usage":
                key = "known:usage"
            elif period == "one_time":
                key = "known:one_time"
            elif period in {"day", "week", "month", "year"}:
                key = "known:recurring"
            elif value.get("amount") is not None and _is_zero(value["amount"]):
                key = "known:zero"
        term = map_term(crosswalk, "billing_class", key or "unknown")
        offers.append({"claim": claim["id"], "offering_id": value.get("offering_id"), **term})
    applied = {o["applied"] for o in offers}
    single = applied.pop() if len(applied) == 1 else None
    return {"state": "claims_present", "offers": offers, "billing_class": {
        "applied": single or "unknown",
        "reason": None if single else "offers do not resolve to one exact billing class"}}


def _is_zero(amount):
    text = str(amount).strip()
    return bool(text) and text.replace(".", "", 1).isdigit() and float(text) == 0


def _paper(crosswalk, record):
    facts = [{"subject": record["record_id"], "record_shape": "scholarly_record"}]
    table = crosswalk["research_path_kinds"]["paths"]
    context = []
    for ref in record.get("upstream_refs", []):
        kinds = table.get(ref["path"]) if ref.get("repository") == crosswalk["research_path_kinds"]["repository"] else None
        context.append({"path": ref["path"], "commit": ref.get("commit"), "kinds": kinds or [],
                        "match": "listed" if kinds else "unlisted"})
    url = record["manifestation"].get("canonical_url")
    links = [{"url": url, "role": "manifestation", "accessed_on": None, "availability": "not_recorded"}] if url else []
    pricing = {"state": "not_applicable", "billing_class": {"applied": None, "reason": "papers are not priced components"}}
    return facts, {"research_kind_context": context}, links, pricing, [], []


def _agent_platform(crosswalk, record):
    facts = [{"subject": record["record_id"], "record_shape": "agent_platform_record"}]
    issues, refs, links = [], [], []
    for element in record["elements"]:
        if element["status"] != "evidenced":
            issues.append(f"element {element['element_id']} is unknown ({element['unknown_reason']}); "
                          "no builder kind is linked")
            continue
        facts.append({"subject": element["element_id"], "role": element["role"]})
        ref = element["research_catalog_ref"]
        if ref:
            refs.append({"subject": element["element_id"], **ref, "id": ref["id"], "kind": ref["kind"]})
        links += [{"url": item["source_uri"], "role": element["role"], "accessed_on": None,
                   "availability": "not_recorded", "register_id": item.get("register_id")}
                  for item in element["evidence"]]
    pricing = {"state": "not_captured", "billing_class": {
        "applied": "unknown", "reason": "the provisional platform record carries no price"}}
    return facts, {"research_catalog_refs": refs}, links, pricing, [], issues


ADAPTERS = {"datasets": _dataset, "applications": _application, "papers": _paper,
            "cloud-agents": _agent_platform}


def link_record(record, source, schema_bytes, *, crosswalk=None, locator=None, allow_provisional=False):
    """Return a fail-closed link report for one directory record.

    ``allow_provisional`` previews records from a provisional, unaccepted producer schema; the
    report is then marked ``provisional`` and remains ineligible for publication.
    """
    crosswalk = crosswalk or load_crosswalk()
    report = {"report_version": REPORT_VERSION, "crosswalk_version": crosswalk["schema_version"],
              "decision_status": "proposed", "publication_eligible": False, "source": source,
              "locator": locator, "record_id": record.get("record_id"),
              "synthetic": record.get("synthetic") is True}
    pinned, problems = _schema_gate(crosswalk, source, record, schema_bytes, allow_provisional)
    if problems:
        return {**report, "status": "quarantined", "issues": problems, "kind_links": []}
    if crosswalk["sources"][source]["producer_status"] == "provisional_unaccepted":
        report["provisional"] = True
    report["pinned_schema"] = {"repository": crosswalk["sources"][source]["repository"],
                               "commit": crosswalk["sources"][source]["commit"], **pinned}
    try:
        facts, vocabulary, links, pricing, relations, issues = ADAPTERS[source](crosswalk, record)
    except (KeyError, TypeError, AttributeError) as exc:
        return {**report, "status": "quarantined", "kind_links": [],
                "issues": [f"record lacks a field the pinned schema requires: {exc!s}"]}
    kind_links = _kind_links(crosswalk, source, facts)
    subjects = {}
    for facts_item in facts:
        if "claim_field" not in facts_item:  # claims are attributes unless a rule derives a subject
            subjects.setdefault(facts_item["subject"], [])
    for link in kind_links:
        subjects.setdefault(link["subject"], []).append(link)
    subject_status = {subject: _status(links) for subject, links in subjects.items()}
    candidates = {subject: sorted({k for link in links for k in link["builder_kinds"]
                                   if link["status"] in {"candidate", "ambiguous"}})
                  for subject, links in subjects.items()}
    candidates = {subject: kinds for subject, kinds in candidates.items() if kinds}
    status = subject_status.get(record.get("record_id"), "unmapped")
    if status == "unmapped":
        issues = issues + ["no crosswalk rule matches the record's own subject"]
    research_refs = vocabulary.pop("research_catalog_refs", [])
    for ref in research_refs:
        if ref["kind"] not in candidates.get(ref["subject"], []):
            subject_status[ref["subject"]] = "conflict"
            issues = issues + [f"{ref['subject']}: research proposal {ref['id']} is kind {ref['kind']!r}, "
                               "outside the crosswalk candidates"]
    all_kinds = sorted({k for kinds in candidates.values() for k in kinds})
    return {**report, "status": status, "subject_status": subject_status, "kind_links": kind_links,
            "builder_kind_candidates": candidates, "research_catalog_refs": research_refs,
            "missing_required_spec_fields": _missing_required(crosswalk, all_kinds),
            "vocabulary": vocabulary, "links": links, "pricing": pricing,
            "relations": relations, "issues": issues}


def _status(links):
    statuses = {link["status"] for link in links}
    kinds = {k for link in links if link["status"] in {"candidate", "ambiguous"} for k in link["builder_kinds"]}
    if not links:
        return "unmapped"
    if "ambiguous" in statuses or len(kinds) > 1:
        return "ambiguous"
    if "candidate" in statuses:
        return "candidate"
    if statuses == {"no_builder_kind"}:
        return "no_builder_kind"
    return "undetermined"


def assert_kind(report, kind, *, subject=None, crosswalk=None):
    """Reject forcing a record (or one of its subjects) into an unsupported builder kind."""
    crosswalk = crosswalk or load_crosswalk()
    if kind not in crosswalk["builder_registry"]["kinds"]:
        raise DirectoryLinkError(f"{kind!r} is not one of the 29 frozen builder kinds")
    if report["status"] == "quarantined":
        raise DirectoryLinkError("quarantined records cannot be linked to a builder kind")
    subject = subject or report["record_id"]
    if report.get("subject_status", {}).get(subject) == "conflict":
        raise DirectoryLinkError(f"{subject!r} has a research kind conflict")
    if kind not in report.get("builder_kind_candidates", {}).get(subject, []):
        raise DirectoryLinkError(f"{subject!r} has no crosswalk link to {kind!r}")
    return True
