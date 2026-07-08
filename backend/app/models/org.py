from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class Organization(Base, UUIDPk, TimestampMixin):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(unique=True)
