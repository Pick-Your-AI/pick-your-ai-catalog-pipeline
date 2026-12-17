"""Taxonomy and relationship checks (synthetic, offline). See docs/contracts/taxonomy-projection.md."""
from .projection import (RelationshipError, TaxonomyError, facet_counts, project,
                         relationship_errors, taxonomy_errors)

__all__ = ["RelationshipError", "TaxonomyError", "facet_counts", "project",
           "relationship_errors", "taxonomy_errors"]
