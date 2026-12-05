"""FastAPI application exposing OpsTriage ingestion, triage, alerting, and analytics endpoints."""

from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, File, HTTPException, Query, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import AlertLog, IngestionLog, Ticket
from app.schemas import (
    AlertLogResponse,
    CsvUploadSummary,
    IngestionLogResponse,
    MetricsResponse,
    SlaCheckResponse,
    TicketCreate,
    TicketIngestResult,
    TicketResponse,
    TicketUpdate,
)
from app.services.alerts import check_and_alert_sla_breaches
from app.services.ingestion import ingest_csv_bytes, ingest_single_ticket
from app.services.triage import compute_sla_due_at


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Ensure database tables exist before serving requests."""
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="OpsTriage API",
    description="Automated messy data ingestion, issue triage, SLA tracking, and webhook alerting.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check() -> dict[str, str]:
    """Liveness check endpoint."""
    return {"status": "ok"}


@app.post("/tickets", response_model=TicketIngestResult)
def create_ticket(
    payload: TicketCreate,
    response: Response,
    db: Session = Depends(get_db),
) -> TicketIngestResult:
    """Ingest, clean, deduplicate, and auto-triage a single ticket."""
    try:
        ticket, created = ingest_single_ticket(
            db, payload.model_dump(), default_source=payload.source
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return TicketIngestResult(
        created=created,
        duplicate=not created,
        ticket=TicketResponse.model_validate(ticket),
    )


@app.post("/upload-csv", response_model=CsvUploadSummary)
async def upload_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> CsvUploadSummary:
    """Bulk-ingest a messy CSV file of support/operations tickets."""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a .csv file.",
        )

    content = await file.read()
    if not content.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded CSV file is empty.",
        )

    return ingest_csv_bytes(db, content, filename=file.filename)


@app.get("/tickets", response_model=list[TicketResponse])
def list_tickets(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    category: str | None = Query(default=None),
    sla_breached: bool | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[Ticket]:
    """List tickets with optional operational filters."""
    query = select(Ticket)

    if status_filter:
        query = query.where(Ticket.status == status_filter)
    if priority:
        query = query.where(Ticket.priority == priority)
    if category:
        query = query.where(Ticket.category == category)
    if sla_breached is not None:
        query = query.where(Ticket.sla_breached == sla_breached)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.where(
            or_(
                Ticket.title.ilike(pattern),
                Ticket.description.ilike(pattern),
                Ticket.requester_email.ilike(pattern),
            )
        )

    query = query.order_by(desc(Ticket.created_at), desc(Ticket.id)).limit(limit)
    return list(db.scalars(query).all())


@app.get("/tickets/{ticket_id}", response_model=TicketResponse)
def get_ticket(ticket_id: int, db: Session = Depends(get_db)) -> Ticket:
    """Retrieve a single ticket by ID."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    return ticket


@app.patch("/tickets/{ticket_id}", response_model=TicketResponse)
def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
) -> Ticket:
    """Update ticket status, priority, or category."""
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    now = datetime.now(timezone.utc).replace(tzinfo=None)

    if payload.priority is not None and payload.priority != ticket.priority:
        ticket.priority = payload.priority
        ticket.sla_due_at = compute_sla_due_at(ticket.created_at, payload.priority)
        if ticket.status != "Resolved":
            ticket.sla_breached = ticket.sla_due_at < now

    if payload.category is not None:
        ticket.category = payload.category

    if payload.status is not None:
        ticket.status = payload.status
        if payload.status == "Resolved":
            ticket.resolved_at = ticket.resolved_at or now
            ticket.sla_breached = False
        else:
            ticket.resolved_at = None
            ticket.sla_breached = ticket.sla_due_at < now

    ticket.updated_at = now
    db.commit()
    db.refresh(ticket)
    return ticket


@app.post("/alerts/check-sla", response_model=SlaCheckResponse)
def run_sla_check(db: Session = Depends(get_db)) -> SlaCheckResponse:
    """Scan open tickets for SLA breaches and trigger alerts."""
    checked, breached, alerts_created = check_and_alert_sla_breaches(db)
    return SlaCheckResponse(
        checked_open_tickets=checked,
        newly_breached_count=breached,
        alerts_created=alerts_created,
    )


@app.get("/metrics", response_model=MetricsResponse)
def get_metrics(db: Session = Depends(get_db)) -> MetricsResponse:
    """Return aggregate operational metrics, ingestion history, and recent alerts."""
    tickets = list(db.scalars(select(Ticket)).all())

    status_counts = Counter(t.status for t in tickets)
    category_counts = Counter(t.category for t in tickets)
    priority_counts = Counter(t.priority for t in tickets)

    high_open = sum(1 for t in tickets if t.priority == "High" and t.status != "Resolved")
    breached_open = sum(1 for t in tickets if t.sla_breached and t.status != "Resolved")

    resolution_durations = [
        max((t.resolved_at - t.created_at).total_seconds() / 3600.0, 0.0)
        for t in tickets
        if t.resolved_at is not None
    ]
    avg_res = (
        round(sum(resolution_durations) / len(resolution_durations), 2)
        if resolution_durations
        else None
    )

    recent_ingestions = list(
        db.scalars(select(IngestionLog).order_by(desc(IngestionLog.id)).limit(10)).all()
    )
    recent_alerts = list(
        db.scalars(select(AlertLog).order_by(desc(AlertLog.id)).limit(15)).all()
    )

    return MetricsResponse(
        total_tickets=len(tickets),
        open_tickets=status_counts.get("Open", 0),
        in_progress_tickets=status_counts.get("In Progress", 0),
        resolved_tickets=status_counts.get("Resolved", 0),
        high_priority_open=high_open,
        sla_breached_open=breached_open,
        avg_resolution_hours=avg_res,
        by_category=dict(category_counts),
        by_priority=dict(priority_counts),
        by_status=dict(status_counts),
        recent_ingestions=[
            IngestionLogResponse.model_validate(item) for item in recent_ingestions
        ],
        recent_alerts=[AlertLogResponse.model_validate(item) for item in recent_alerts],
    )
