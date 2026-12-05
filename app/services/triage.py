"""Automated category classification, priority scoring, and SLA calculation."""

from datetime import datetime, timedelta

from app.config import settings

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Access": (
        "login",
        "log in",
        "password",
        "locked out",
        "2fa",
        "otp",
        "sso",
        "permission",
        "access",
        "unauthorized",
        "account locked",
    ),
    "Billing": (
        "invoice",
        "payment",
        "refund",
        "charged",
        "charge",
        "billing",
        "subscription",
        "credit card",
        "upi",
        "receipt",
    ),
    "Technical": (
        "error",
        "crash",
        "bug",
        "outage",
        "down",
        "500",
        "timeout",
        "slow",
        "api",
        "database",
        "sync",
        "broken",
        "fail",
    ),
}

HIGH_PRIORITY_KEYWORDS: tuple[str, ...] = (
    "outage",
    "system down",
    "site down",
    "production",
    "urgent",
    "critical",
    "immediately",
    "asap",
    "crash",
    "500",
    "security",
    "breach",
    "locked out",
    "cannot login",
    "can't login",
    "payment failed",
    "charged twice",
    "blocked",
)

MEDIUM_PRIORITY_KEYWORDS: tuple[str, ...] = (
    "error",
    "bug",
    "slow",
    "timeout",
    "refund",
    "invoice",
    "permission",
    "access",
    "password",
    "sync",
    "broken",
)

CATEGORY_ALIASES: dict[str, str] = {
    "tech": "Technical",
    "technical": "Technical",
    "engineering": "Technical",
    "bug": "Technical",
    "billing": "Billing",
    "finance": "Billing",
    "payment": "Billing",
    "access": "Access",
    "auth": "Access",
    "security": "Access",
    "general": "General",
}

PRIORITY_ALIASES: dict[str, str] = {
    "p1": "High",
    "high": "High",
    "urgent": "High",
    "critical": "High",
    "sev1": "High",
    "p2": "Medium",
    "medium": "Medium",
    "med": "Medium",
    "normal": "Medium",
    "sev2": "Medium",
    "p3": "Low",
    "low": "Low",
    "minor": "Low",
    "sev3": "Low",
}

STATUS_ALIASES: dict[str, str] = {
    "open": "Open",
    "new": "Open",
    "pending": "Open",
    "in progress": "In Progress",
    "in_progress": "In Progress",
    "working": "In Progress",
    "resolved": "Resolved",
    "closed": "Resolved",
    "done": "Resolved",
}


def normalize_status(raw_status: str | None) -> str:
    """Map messy status strings to canonical values."""
    if not raw_status:
        return "Open"
    return STATUS_ALIASES.get(raw_status.strip().lower(), "Open")


def classify_category(title: str, description: str, explicit_category: str | None = None) -> str:
    """Assign a canonical category from explicit input or keyword scoring."""
    if explicit_category:
        mapped = CATEGORY_ALIASES.get(explicit_category.strip().lower())
        if mapped:
            return mapped

    text = f"{title} {description}".lower()
    scores: dict[str, int] = {}
    for category, keywords in CATEGORY_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in text)
        if score > 0:
            scores[category] = score

    if not scores:
        return "General"
    return max(scores, key=lambda key: scores[key])


def classify_priority(title: str, description: str, explicit_priority: str | None = None) -> str:
    """Assign High/Medium/Low priority from explicit hints or urgency signals."""
    if explicit_priority:
        mapped = PRIORITY_ALIASES.get(explicit_priority.strip().lower())
        if mapped:
            return mapped

    text = f"{title} {description}".lower()
    if any(kw in text for kw in HIGH_PRIORITY_KEYWORDS):
        return "High"
    if any(kw in text for kw in MEDIUM_PRIORITY_KEYWORDS):
        return "Medium"
    return "Low"


def compute_sla_due_at(created_at: datetime, priority: str) -> datetime:
    """Compute the SLA resolution deadline for a ticket priority."""
    hours_map = {
        "High": settings.sla_high_hours,
        "Medium": settings.sla_medium_hours,
        "Low": settings.sla_low_hours,
    }
    hours = hours_map.get(priority, settings.sla_low_hours)
    return created_at + timedelta(hours=hours)
