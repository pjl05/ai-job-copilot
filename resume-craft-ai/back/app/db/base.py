"""Declarative base used by all ORM models.

Split into its own module to break the circular import between `app.models` and
`app.db.session`.
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
