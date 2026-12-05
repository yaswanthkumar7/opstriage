"""Alerting engine for High-Priority arrivals and SLA breaches."""

from datetime import datetime, timezone
import logging

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AlertLog, Ticket

logger = logging.getLogger("opstriage.alerts")


def send_alert(db: Session, ticket: Ticket, alert_type: str, message: str) -> AlertLog | None:
    """Record and optionally dispatch a webhook alert without duplicating per ticket/type."""
    existing = db.scalar(
        select(AlertLog).where(
            AlertLog.ticket_id == ticket.id,
            AlertLog.alert_type == alert_type,
        )
    )
    if existing is not None:
        return None

    channel = "console"
    status = "logged"

    if settings.webhook_url:
        channel = "webhook"
        payload = {"content": message, "text": message}
        try:
            response = httpx.post(settings.webhook_url, json=payload, timeout=5.0)
            status = "sent" if response.is_success else f"failed_{response.status_code}"
        except httpx.HTTPError as exc:
            logger.warning("Webhook delivery failed for ticket %s: %s", ticket.id, exc)
            status = "failed"
    else:
        logger.info("[%s] %s", alert_type, message)

    alert = AlertLog(
        ticket_id=ticket.id,
        alert_type=alert_type,
        channel=channel,
        status=status,
        message=message,
    )
    db.add(alert)
    db.flush()
    return alert


def check_and_alert_sla_breaches(
    db: Session, now: datetime | None = None
) -> tuple[int, int, int]:
    """Flag overdue unresolved tickets as SLA breached and emit alerts."""
    current_time = now or datetime.now(timezone.utc).replace(tzinfo=None)

    open_tickets = list(
        db.scalars(select(Ticket).where(Ticket.status != "Resolved")).all()
    )

    newly_breached = 0
    alerts_created = 0

    for ticket in open_tickets:
        if ticket.sla_due_at < current_time:
            if not ticket.sla_breached:
                ticket.sla_breached = True
                newly_breached += 1

            message = (
                f"SLA BREACH: Ticket #{ticket.id} ({ticket.priority} / {ticket.category}) "
                f"'{ticket.title}' exceeded SLA deadline ({ticket.sla_due_at.isoformat()} UTC)."
            )
            created_alert = send_alert(db, ticket, "SLA_BREACH", message)
            if created_alert is not None:
                alerts_created += 1

    db.commit()
    return len(open_tickets), newly_breached, alerts_created
