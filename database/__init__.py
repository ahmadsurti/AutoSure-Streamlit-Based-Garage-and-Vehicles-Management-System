"""Database layer. Importing anything from `database` also switches on the audit trail."""

from database import audit  # noqa: F401  (registers the after_flush audit hook)
