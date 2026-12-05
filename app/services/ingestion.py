"""Single-ticket and bulk CSV ingestion pipeline."""

import csv
from datetime import datetime, timezone
import io
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import IngestionLog, Ticket
from app.schemas import CsvUploadSummary
from app.services.alerts import send_alert
from app.services.cleaner import clean_ticket_record
from app.services.triage import (
    classify_category,
    classify_priority,
    compute_sla_due_at,
    normalize_status,
)


def _ingest_cleaned_dict(
    db: Session,
    raw_data: dict[str, Any],
    default_source: str,
) -> tuple[Ticket, bool]:
    """Clean, deduplicate, triage, and persist one ticket. Returns (ticket, created)."""
    cleaned = clean_ticket_record(raw_data, default_source=default_source)

    existing = db.scalar(
        select(Ticket).where(Ticket.fingerprint == cleaned.fingerprint)
    )
    if existing is not None:
        return existing, False

    category = classify_category(cleaned.title, cleaned.description, cleaned.raw_category)
    priority = classify_priority(cleaned.title, cleaned.description, cleaned.raw_priority)
    status = normalize_status(cleaned.raw_status)
    sla_due_at = compute_sla_due_at(cleaned.created_at, priority)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    resolved_at = now if status == "Resolved" else None
    sla_breached = status != "Resolved" and sla_due_at < now

    ticket = Ticket(
        external_id=cleaned.external_id,
        fingerprint=cleaned.fingerprint,
        title=cleaned.title,
        description=cleaned.description,
        requester_name=cleaned.requester_name,
        requester_email=cleaned.requester_email,
        source=cleaned.source,
        category=category,
        priority=priority,
        status=status,
        sla_due_at=sla_due_at,
        sla_breached=sla_breached,
        created_at=cleaned.created_at,
        updated_at=now,
        resolved_at=resolved_at,
    )
    db.add(ticket)
    db.flush()

    if ticket.priority == "High" and ticket.status != "Resolved":
        send_alert(
            db,
            ticket,
            "HIGH_PRIORITY",
            f"HIGH PRIORITY Ticket #{ticket.id} ({ticket.category}): '{ticket.title}' from {ticket.requester_email}.",
        )
    if ticket.sla_breached:
        send_alert(
            db,
            ticket,
            "SLA_BREACH",
            f"SLA BREACH on ingestion: Ticket #{ticket.id} '{ticket.title}' due at {ticket.sla_due_at.isoformat()} UTC.",
        )

    return ticket, True


def ingest_single_ticket(
    db: Session, raw_data: dict[str, Any], default_source: str = "api"
) -> tuple[Ticket, bool]:
    """Ingest a single ticket from the REST API and record an ingestion log."""
    ticket, created = _ingest_cleaned_dict(db, raw_data, default_source=default_source)
    db.add(
        IngestionLog(
            source_name=f"api:{ticket.source}",
            total_rows=1,
            inserted_count=1 if created else 0,
            duplicate_count=0 if created else 1,
            rejected_count=0,
        )
    )
    db.commit()
    db.refresh(ticket)
    return ticket, created


def _decode_csv_bytes(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def ingest_csv_bytes(db: Session, content: bytes, filename: str) -> CsvUploadSummary:
    """Ingest a messy CSV file row-by-row with deduplication and error reporting."""
    text = _decode_csv_bytes(content)
    reader = csv.DictReader(io.StringIO(text))

    total_rows = 0
    inserted_count = 0
    duplicate_count = 0
    rejected_count = 0
    errors: list[str] = []

    for row_index, row in enumerate(reader, start=2):
        total_rows += 1
        try:
            _, created = _ingest_cleaned_dict(db, row, default_source="csv")
            if created:
                inserted_count += 1
            else:
                duplicate_count += 1
        except ValueError as exc:
            rejected_count += 1
            errors.append(f"Line {row_index}: {exc}")

    db.add(
        IngestionLog(
            source_name=filename or "upload.csv",
            total_rows=total_rows,
            inserted_count=inserted_count,
            duplicate_count=duplicate_count,
            rejected_count=rejected_count,
        )
    )
    db.commit()

    return CsvUploadSummary(
        source_name=filename or "upload.csv",
        total_rows=total_rows,
        inserted_count=inserted_count,
        duplicate_count=duplicate_count,
        rejected_count=rejected_count,
        errors=errors,
    )
