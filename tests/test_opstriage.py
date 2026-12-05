"""Automated tests for OpsTriage cleaning, triage, API, deduplication, and SLA alerts."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.services.cleaner import clean_ticket_record, parse_flexible_datetime
from app.services.triage import classify_category, classify_priority


@pytest.fixture()
def client(tmp_path: Path):
    """Create a FastAPI TestClient backed by an isolated temporary SQLite database."""
    db_file = tmp_path / "test_opstriage.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine, future=True
    )
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    test_engine.dispose()


def test_cleaner_normalizes_messy_fields():
    cleaned = clean_ticket_record(
        {
            "title": "",
            "description": "  Cannot   login after 2FA reset   on new phone. ",
            "requester_email": "  USER@Example.COM ",
            "created_at": "03/12/2026",
        }
    )
    assert cleaned.title == "Cannot login after 2FA reset on new phone."
    assert cleaned.requester_email == "user@example.com"
    assert cleaned.created_at.year == 2026
    assert cleaned.created_at.month == 12
    assert cleaned.created_at.day == 3


def test_cleaner_rejects_empty_row():
    with pytest.raises(ValueError):
        clean_ticket_record({"title": "   ", "description": ""})


def test_flexible_datetime_handles_invalid_gracefully():
    parsed = parse_flexible_datetime("not-a-valid-date")
    assert parsed.tzinfo is None


def test_triage_classification_rules():
    assert classify_category("500 API error", "Database timeout on checkout") == "Technical"
    assert classify_category("Double charge", "Customer charged twice, needs refund") == "Billing"
    assert classify_category("Locked out", "Cannot login after SSO change") == "Access"
    assert classify_category("Feature idea", "Add dark theme to settings") == "General"

    assert classify_priority("Outage", "Production site down immediately") == "High"
    assert classify_priority("Slow export", "CSV export timeout") == "Medium"
    assert classify_priority("Question", "Where can I find documentation?") == "Low"


def test_api_single_ticket_and_deduplication(client: TestClient):
    payload = {
        "title": "Checkout 500 error",
        "description": "Production checkout outage affecting customers.",
        "requester_name": "Yashwanth",
        "requester_email": "yashwanth@acme.com",
    }

    first = client.post("/tickets", json=payload)
    assert first.status_code == 201
    first_data = first.json()
    assert first_data["created"] is True
    assert first_data["duplicate"] is False
    assert first_data["ticket"]["category"] == "Technical"
    assert first_data["ticket"]["priority"] == "High"

    # Submitting with extra whitespace/casing should be detected as a duplicate
    dup_payload = {
        **payload,
        "title": "  checkout 500 ERROR ",
        "requester_email": "YASHWANTH@ACME.COM",
    }
    second = client.post("/tickets", json=dup_payload)
    assert second.status_code == 200
    second_data = second.json()
    assert second_data["created"] is False
    assert second_data["duplicate"] is True
    assert second_data["ticket"]["id"] == first_data["ticket"]["id"]


def test_csv_upload_sla_check_and_status_update(client: TestClient):
    sample_csv = Path(__file__).resolve().parent.parent / "data" / "sample_messy_tickets.csv"
    with sample_csv.open("rb") as f:
        upload_res = client.post(
            "/upload-csv",
            files={"file": ("sample_messy_tickets.csv", f.read(), "text/csv")},
        )

    assert upload_res.status_code == 200
    summary = upload_res.json()
    assert summary["total_rows"] == 11
    assert summary["inserted_count"] == 9
    assert summary["duplicate_count"] == 1
    assert summary["rejected_count"] == 1

    sla_res = client.post("/alerts/check-sla")
    assert sla_res.status_code == 200
    assert sla_res.json()["checked_open_tickets"] >= 1

    tickets_res = client.get("/tickets", params={"priority": "High"})
    assert tickets_res.status_code == 200
    high_tickets = tickets_res.json()
    assert len(high_tickets) >= 1

    ticket_id = high_tickets[0]["id"]
    patch_res = client.patch(f"/tickets/{ticket_id}", json={"status": "Resolved"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "Resolved"
    assert patch_res.json()["resolved_at"] is not None

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    metrics = metrics_res.json()
    assert metrics["total_tickets"] == 9
    assert metrics["resolved_tickets"] >= 2
    assert len(metrics["recent_alerts"]) >= 1
