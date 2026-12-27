"""Offline identity rules for synthetic catalog entities (CP-05.01 draft).

Not a deployed resolver. See docs/identity.md.
"""
from src.identity.keys import (
    IDENTITY_KINDS,
    SCHEMA_VERSION,
    IdentityError,
    candidates_for_label,
    canonical_key,
    check_registry,
    relabel,
    resolve,
    validate_identity,
)

__all__ = [
    "IDENTITY_KINDS",
    "SCHEMA_VERSION",
    "IdentityError",
    "candidates_for_label",
    "canonical_key",
    "check_registry",
    "relabel",
    "resolve",
    "validate_identity",
]
