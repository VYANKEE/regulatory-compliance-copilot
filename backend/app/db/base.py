"""SQLAlchemy declarative base -- all models inherit from it."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
