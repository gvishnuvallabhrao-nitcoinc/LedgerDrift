#!/usr/bin/env python
"""Clears ingestion/reconciliation data for a customer (or all customers) so
there's a clean slate before a demo.

Deletes manual_matches, recovery_cases, reconciliation_runs, contract_terms,
contracts, and invoices for the targeted customer(s). Customers themselves are left intact
unless --delete-customer is also passed — the point is to wipe a customer's
*data*, not necessarily the customer record.

Usage (run inside the backend container):

    python scripts/reset_demo_data.py --list
    python scripts/reset_demo_data.py --customer "Globex Corp" --yes
    python scripts/reset_demo_data.py --customer-prefix "Test" --yes
    python scripts/reset_demo_data.py --all --yes

    docker compose exec backend python scripts/reset_demo_data.py --list
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.session import SessionLocal  # noqa: E402
from app.models.contract import Contract  # noqa: E402
from app.models.contract_term import ContractTerm  # noqa: E402
from app.models.customer import Customer  # noqa: E402
from app.models.invoice import Invoice  # noqa: E402
from app.models.manual_match import ManualMatch  # noqa: E402
from app.models.reconciliation_run import ReconciliationRun  # noqa: E402
from app.models.recovery_case import RecoveryCase  # noqa: E402


def list_customers(db) -> None:
    customers = db.query(Customer).order_by(Customer.name).all()
    if not customers:
        print("No customers found.")
        return
    print(f"{'Customer':<30} {'Contracts':>10} {'Invoices':>10} {'Cases':>10}")
    for c in customers:
        n_contracts = db.query(Contract).filter(Contract.customer_id == c.id).count()
        n_invoices = db.query(Invoice).filter(Invoice.customer_id == c.id).count()
        n_cases = db.query(RecoveryCase).filter(RecoveryCase.customer_id == c.id).count()
        print(f"{c.name:<30} {n_contracts:>10} {n_invoices:>10} {n_cases:>10}")


def reset_customer(db, customer: Customer, delete_customer: bool) -> None:
    contract_ids = [row[0] for row in db.query(Contract.id).filter(Contract.customer_id == customer.id)]

    # manual_matches references invoices/terms/cases, so it goes first.
    db.query(ManualMatch).filter(ManualMatch.customer_id == customer.id).delete(synchronize_session=False)
    db.query(RecoveryCase).filter(RecoveryCase.customer_id == customer.id).delete(synchronize_session=False)
    db.query(ReconciliationRun).filter(ReconciliationRun.customer_id == customer.id).delete(
        synchronize_session=False
    )
    if contract_ids:
        db.query(ContractTerm).filter(ContractTerm.contract_id.in_(contract_ids)).delete(
            synchronize_session=False
        )
    db.query(Contract).filter(Contract.customer_id == customer.id).delete(synchronize_session=False)
    db.query(Invoice).filter(Invoice.customer_id == customer.id).delete(synchronize_session=False)

    if delete_customer:
        db.delete(customer)

    print(f"  reset: {customer.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--customer", help="Exact customer name to reset")
    target.add_argument("--customer-prefix", help="Reset every customer whose name starts with this prefix")
    target.add_argument("--all", action="store_true", help="Reset every customer")
    parser.add_argument("--list", action="store_true", help="List customers and their data counts, then exit")
    parser.add_argument(
        "--delete-customer", action="store_true", help="Also delete the customer record itself, not just its data"
    )
    parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.list:
            list_customers(db)
            return

        if args.customer:
            targets = db.query(Customer).filter(Customer.name == args.customer).all()
        elif args.customer_prefix:
            targets = db.query(Customer).filter(Customer.name.like(f"{args.customer_prefix}%")).all()
        elif args.all:
            targets = db.query(Customer).all()
        else:
            parser.error("Specify one of --customer, --customer-prefix, --all, or --list")
            return

        if not targets:
            print("No matching customers found.")
            return

        print("About to reset data for:")
        for c in targets:
            print(f"  - {c.name}" + (" (and delete the customer record)" if args.delete_customer else ""))

        if not args.yes:
            confirm = input(f"Proceed with resetting {len(targets)} customer(s)? [y/N] ")
            if confirm.strip().lower() != "y":
                print("Aborted.")
                return

        for c in targets:
            reset_customer(db, c, args.delete_customer)

        db.commit()
        print(f"Done — reset {len(targets)} customer(s).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
