"""Streamlit Ops Dashboard for OpsTriage."""

import os
from pathlib import Path

import httpx
import pandas as pd
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
SAMPLE_CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "sample_messy_tickets.csv"

st.set_page_config(page_title="OpsTriage Dashboard", page_icon="🚨", layout="wide")


def api_get(path: str, params: dict | None = None):
    response = httpx.get(f"{API_BASE_URL}{path}", params=params, timeout=10.0)
    response.raise_for_status()
    return response.json()


def api_post(path: str, json_data: dict | None = None, files: dict | None = None):
    response = httpx.post(f"{API_BASE_URL}{path}", json=json_data, files=files, timeout=15.0)
    response.raise_for_status()
    return response.json()


def api_patch(path: str, json_data: dict):
    response = httpx.patch(f"{API_BASE_URL}{path}", json=json_data, timeout=10.0)
    response.raise_for_status()
    return response.json()


st.title("OpsTriage — Automated Ingestion & SLA Dashboard")
st.caption("Forward Deployed Engineering Ops Portal | FastAPI + SQLAlchemy + Streamlit")

try:
    metrics = api_get("/metrics")
except httpx.HTTPError as exc:
    st.error(
        f"Cannot connect to OpsTriage API at `{API_BASE_URL}`. "
        f"Start the backend with `uvicorn app.main:app --reload`.\n\nDetails: {exc}"
    )
    st.stop()

# --- Top KPIs ---
col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Total Tickets", metrics["total_tickets"])
col2.metric("Open / In Progress", metrics["open_tickets"] + metrics["in_progress_tickets"])
col3.metric("High Priority Open", metrics["high_priority_open"])
col4.metric("SLA Breached (Open)", metrics["sla_breached_open"])
avg_hrs = metrics["avg_resolution_hours"]
col5.metric("Avg Resolution (hrs)", f"{avg_hrs:.2f}" if avg_hrs is not None else "N/A")

# --- Sidebar: Ingestion & SLA Actions ---
with st.sidebar:
    st.header("Data Ingestion")

    uploaded_file = st.file_uploader("Upload Messy CSV", type=["csv"])
    if uploaded_file is not None and st.button("Ingest Uploaded CSV", use_container_width=True):
        result = api_post(
            "/upload-csv",
            files={"file": (uploaded_file.name, uploaded_file.getvalue(), "text/csv")},
        )
        st.success(
            f"Inserted: {result['inserted_count']} | "
            f"Duplicates: {result['duplicate_count']} | "
            f"Rejected: {result['rejected_count']}"
        )
        if result["errors"]:
            with st.expander("Rejected Row Details"):
                for err in result["errors"]:
                    st.write(err)
        st.rerun()

    if SAMPLE_CSV_PATH.exists() and st.button("Load Sample Messy CSV", use_container_width=True):
        result = api_post(
            "/upload-csv",
            files={
                "file": (
                    SAMPLE_CSV_PATH.name,
                    SAMPLE_CSV_PATH.read_bytes(),
                    "text/csv",
                )
            },
        )
        st.info(
            f"Sample Loaded — Inserted: {result['inserted_count']}, "
            f"Duplicates: {result['duplicate_count']}, "
            f"Rejected: {result['rejected_count']}"
        )
        st.rerun()

    st.divider()
    st.header("Submit Single Ticket")
    with st.form("new_ticket_form"):
        t_title = st.text_input("Title (optional — auto-generated if blank)")
        t_desc = st.text_area("Description *", placeholder="e.g., Production API returning 500 error")
        t_name = st.text_input("Requester Name", placeholder="Aarav Sharma")
        t_email = st.text_input("Requester Email", placeholder="aarav@company.com")
        submitted = st.form_submit_button("Submit & Auto-Triage", use_container_width=True)
        if submitted:
            if not t_desc.strip():
                st.warning("Description is required.")
            else:
                res = api_post(
                    "/tickets",
                    json_data={
                        "title": t_title or None,
                        "description": t_desc,
                        "requester_name": t_name or None,
                        "requester_email": t_email or None,
                        "source": "dashboard",
                    },
                )
                if res["duplicate"]:
                    st.warning(f"Duplicate detected (existing Ticket #{res['ticket']['id']}).")
                else:
                    tk = res["ticket"]
                    st.success(
                        f"Created Ticket #{tk['id']} -> {tk['category']} / {tk['priority']}"
                    )
                st.rerun()

    st.divider()
    if st.button("Run SLA Breach Check", type="primary", use_container_width=True):
        sla_res = api_post("/alerts/check-sla")
        st.info(
            f"Checked {sla_res['checked_open_tickets']} open tickets | "
            f"Newly breached: {sla_res['newly_breached_count']} | "
            f"Alerts logged: {sla_res['alerts_created']}"
        )
        st.rerun()

# --- Charts ---
chart_col1, chart_col2 = st.columns(2)
with chart_col1:
    st.subheader("Tickets by Category")
    if metrics["by_category"]:
        cat_df = pd.DataFrame(
            list(metrics["by_category"].items()), columns=["Category", "Count"]
        ).set_index("Category")
        st.bar_chart(cat_df)
    else:
        st.info("No ticket data yet. Load the sample CSV from the sidebar to explore.")

with chart_col2:
    st.subheader("Tickets by Priority")
    if metrics["by_priority"]:
        pri_df = pd.DataFrame(
            list(metrics["by_priority"].items()), columns=["Priority", "Count"]
        ).set_index("Priority")
        st.bar_chart(pri_df)
    else:
        st.info("No priority breakdown available yet.")

# --- Filterable Ticket Queue ---
st.subheader("Live Ticket Queue")
f1, f2, f3, f4 = st.columns(4)
status_filter = f1.selectbox("Status", ["All", "Open", "In Progress", "Resolved"])
priority_filter = f2.selectbox("Priority", ["All", "High", "Medium", "Low"])
category_filter = f3.selectbox("Category", ["All", "Technical", "Billing", "Access", "General"])
search_text = f4.text_input("Search", placeholder="keyword or email...")

params = {}
if status_filter != "All":
    params["status"] = status_filter
if priority_filter != "All":
    params["priority"] = priority_filter
if category_filter != "All":
    params["category"] = category_filter
if search_text.strip():
    params["search"] = search_text.strip()

tickets = api_get("/tickets", params=params)

if tickets:
    df = pd.DataFrame(tickets)[
        [
            "id",
            "title",
            "category",
            "priority",
            "status",
            "sla_breached",
            "requester_email",
            "source",
            "created_at",
            "sla_due_at",
        ]
    ]
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.markdown("#### Update Ticket Status")
    u1, u2, u3 = st.columns([2, 2, 1])
    ticket_options = {f"#{t['id']} — {t['title'][:55]} ({t['status']})": t["id"] for t in tickets}
    selected_label = u1.selectbox("Select Ticket", list(ticket_options.keys()))
    new_status = u2.selectbox("New Status", ["Open", "In Progress", "Resolved"])
    if u3.button("Update", use_container_width=True):
        api_patch(f"/tickets/{ticket_options[selected_label]}", json_data={"status": new_status})
        st.success("Ticket updated.")
        st.rerun()
else:
    st.info("No tickets match the current filters.")

# --- Audit Logs ---
log_col1, log_col2 = st.columns(2)
with log_col1:
    st.subheader("Recent Alerts")
    if metrics["recent_alerts"]:
        st.dataframe(
            pd.DataFrame(metrics["recent_alerts"])[
                ["id", "ticket_id", "alert_type", "channel", "status", "message", "created_at"]
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No alerts triggered yet.")

with log_col2:
    st.subheader("Recent Ingestion Batches")
    if metrics["recent_ingestions"]:
        st.dataframe(
            pd.DataFrame(metrics["recent_ingestions"])[
                ["id", "source_name", "total_rows", "inserted_count", "duplicate_count", "rejected_count", "created_at"]
            ],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.caption("No ingestion batches recorded yet.")
