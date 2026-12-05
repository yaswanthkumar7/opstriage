"""Data normalization, date parsing, and deduplication utilities."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import re
from typing import Any

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class CleanedTicket:
    """Validated and normalized ticket fields ready for triage."""

    external_id: str | None
    fingerprint: str
    title: str
    description: str
    requester_name: str
    requester_email: str
    source: str
    raw_priority: str | None
    raw_category: str | None
    raw_status: str | None
    created_at: datetime


def normalize_whitespace(value: Any) -> str:
    """Collapse repeated whitespace and trim leading/trailing spaces."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def normalize_email(value: Any) -> str:
    """Normalize email addresses and fall back safely when missing or invalid."""
    cleaned = normalize_whitespace(value).lower()
    if cleaned and EMAIL_PATTERN.match(cleaned):
        return cleaned
    return "unknown@example.com"


def parse_flexible_datetime(value: Any) -> datetime:
    """Parse common messy timestamp formats into a naive UTC datetime."""
    cleaned = normalize_whitespace(value)
    if not cleaned:
        return datetime.now(timezone.utc).replace(tzinfo=None)

    iso_candidate = cleaned.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso_candidate)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        pass

    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%m-%d-%Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue

    return datetime.now(timezone.utc).replace(tzinfo=None)


def compute_fingerprint(requester_email: str, title: str, description: str) -> str:
    """Generate a deterministic SHA-256 hash to catch duplicate tickets."""
    canonical = f"{requester_email.lower()}|{title.lower()}|{description.lower()}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _pick_first(row: dict[str, Any], keys: tuple[str, ...]) -> Any:
    lowered = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    for key in keys:
        if key in lowered and normalize_whitespace(lowered[key]):
            return lowered[key]
    return None


def clean_ticket_record(raw: dict[str, Any], default_source: str = "api") -> CleanedTicket:
    """Clean and validate a raw dictionary from an API payload or CSV row."""
    description = normalize_whitespace(
        _pick_first(raw, ("description", "details", "body", "issue", "message"))
    )
    title = normalize_whitespace(_pick_first(raw, ("title", "subject", "summary")))

    if not description and not title:
        raise ValueError("Row rejected: both title and description are empty.")

    if not title:
        title = description[:77] + "..." if len(description) > 80 else description
    if not description:
        description = title

    title = title[:200]
    requester_name = normalize_whitespace(
        _pick_first(raw, ("requester_name", "name", "customer", "user", "sender"))
    ) or "Unknown"
    requester_email = normalize_email(
        _pick_first(raw, ("requester_email", "email", "user_email", "contact"))
    )
    external_id_raw = _pick_first(raw, ("external_id", "ticket_id", "id"))
    external_id = normalize_whitespace(external_id_raw)[:64] if external_id_raw else None
    source = (
        normalize_whitespace(_pick_first(raw, ("source", "channel"))) or default_source
    ).lower()[:50]

    raw_priority = normalize_whitespace(_pick_first(raw, ("priority", "urgency", "severity"))) or None
    raw_category = normalize_whitespace(_pick_first(raw, ("category", "type", "department"))) or None
    raw_status = normalize_whitespace(_pick_first(raw, ("status", "state"))) or None
    created_at = parse_flexible_datetime(
        _pick_first(raw, ("created_at", "timestamp", "date", "submitted_at"))
    )

    fingerprint = compute_fingerprint(requester_email, title, description)

    return CleanedTicket(
        external_id=external_id,
        fingerprint=fingerprint,
        title=title,
        description=description,
        requester_name=requester_name[:120],
        requester_email=requester_email[:160],
        source=source,
        raw_priority=raw_priority,
        raw_category=raw_category,
        raw_status=raw_status,
        created_at=created_at,
    )
