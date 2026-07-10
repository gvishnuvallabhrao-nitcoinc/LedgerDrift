from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import auth, cases, contracts, customers, dashboard, invoices, reconciliation
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title="LedgerDrift", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(customers.router)
app.include_router(contracts.router)
app.include_router(invoices.router)
app.include_router(reconciliation.router)
app.include_router(cases.router)
app.include_router(dashboard.router)


@app.get("/health")
def health():
    return {"status": "ok"}
