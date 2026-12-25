"""Import every application table, so that SQLAlchemy can resolve foreign keys.

Labels are missing on purpose: see `rootcause.evaluation.models`.
"""

from rootcause.identity import models as identity
from rootcause.incidents import models as incidents
from rootcause.investigation import models as investigation
from rootcause.retrieval import models as retrieval

__all__ = ["identity", "incidents", "investigation", "retrieval"]
