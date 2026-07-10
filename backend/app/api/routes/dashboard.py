import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_current_user
from app.db.session import get_db
from app.models.customer import Customer
from app.models.recovery_case import RecoveryCase
from app.services.dashboard import build_dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("")
def get_dashboard(
    customer_id: uuid.UUID | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """ROI aggregates over recovery_cases: leakage identified (split
    recoverable vs. over-billed), recovered, dismissed, still pending, and a
    per-month trend. Scoped to one customer when customer_id is given,
    otherwise the whole org — in which case amounts are grouped per
    currency, never summed across currencies."""
    case_query = db.query(RecoveryCase).filter(RecoveryCase.org_id == current_user.org_id)
    customer_query = db.query(Customer).filter(Customer.org_id == current_user.org_id)
    if customer_id is not None:
        customer = customer_query.filter(Customer.id == customer_id).first()
        if customer is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Customer not found")
        case_query = case_query.filter(RecoveryCase.customer_id == customer_id)
        customers = [customer]
    else:
        customers = customer_query.all()

    currency_by_customer = {c.id: c.currency for c in customers}
    return build_dashboard(case_query.all(), currency_by_customer)
