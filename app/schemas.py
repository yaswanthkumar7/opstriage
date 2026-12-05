"""Pydantic schemas for API requests and responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TicketStatus = Literal["Open", "In Progress", "Resolved"]
TicketPriority = Literal["High", "Medium", "Low"]
TicketCategory = Literal["Technical", "Billing", "Access", "General"]


class TicketCreate(BaseModel):
    """Payload for submitting a single ticket via REST API."""

    external_id: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=200)
    description: str = Field(..., min_length=1)
    requester_name: str | None = Field(default=None, max_length=120)
    requester_email: str | None = Field(default=None, max_length=160)
    source: str = Field(default="api", max_length=50)
    priority: str | None = Field(default=None, max_length=30)
    category: str | None = Field(default=None, max_length=50)
    created_at: str | None = Field(default=None)


class TicketUpdate(BaseModel):
    """Partial update payload for managing ticket triage and resolution."""

    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    category: TicketCategory | None = None


class TicketResponse(BaseModel):
    """Serialized ticket returned by API endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    external_id: str | None
    fingerprint: str
    title: str
    description: str
    requester_name: str
    requester_email: str
    source: str
    category: str
    priority: str
    status: str
    sla_due_at: datetime
    sla_breached: bool
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None


class TicketIngestResult(BaseModel):
    """Result returned after submitting a single ticket."""

    created: bool
    duplicate: bool
    ticket: TicketResponse


class CsvUploadSummary(BaseModel):
    """Summary statistics for a bulk CSV upload."""

    source_name: str
    total_rows: int
    inserted_count: int
    duplicate_count: int
    rejected_count: int
    errors: list[str] = Field(default_factory=list)


class AlertLogResponse(BaseModel):
    """Serialized alert event."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    alert_type: str
    channel: str
    status: str
    message: str
    created_at: datetime


class IngestionLogResponse(BaseModel):
    """Serialized ingestion batch log."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    source_name: str
    total_rows: int
    inserted_count: int
    duplicate_count: int
    rejected_count: int
    created_at: datetime


class MetricsResponse(BaseModel):
    """Aggregated operational KPIs for the dashboard."""

    total_tickets: int
    open_tickets: int
    in_progress_tickets: int
    resolved_tickets: int
    high_priority_open: int
    sla_breached_open: int
    avg_resolution_hours: float | None
    by_category: dict[str, int]
    by_priority: dict[str, int]
    by_status: dict[str, int]
    recent_ingestions: list[IngestionLogResponse]
    recent_alerts: list[AlertLogResponse]


class SlaCheckResponse(BaseModel):
    """Summary returned by the SLA breach check endpoint."""

    checked_open_tickets: int
    newly_breached_count: int
    alerts_created: int
