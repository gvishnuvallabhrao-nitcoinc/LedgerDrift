from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import TimestampMixin, UUIDPk


class XeroToken(Base, UUIDPk, TimestampMixin):
    """The live, rotating Xero OAuth2 token set — kept in the DB rather than
    .env because Xero invalidates the refresh token on every use (single-use,
    rotating), and the backend container can't write .env back (it's passed
    via docker-compose `env_file:`, read once at start, not bind-mounted). A
    refresh that couldn't persist the new refresh token would work exactly
    once and then fail with "Refresh token has been consumed" — which is what
    forced the manual host-side refresh_xero_token.sh dance before this.

    Deliberately a single-row table (the Xero connector is a disclosed,
    hand-configured single-tenant integration — see XeroConnector's docstring),
    seeded from .env's XERO_REFRESH_TOKEN on first use. `get()` returns the one
    row or None.
    """

    __tablename__ = "xero_tokens"

    access_token: Mapped[str] = mapped_column(default="")
    refresh_token: Mapped[str] = mapped_column(default="")
    # When access_token stops being valid. Refresh proactively at/after this.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
