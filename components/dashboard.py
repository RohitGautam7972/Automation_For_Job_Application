from __future__ import annotations

from datetime import date

import streamlit as st

from components.shared import Runtime, active_owner, navigate_to, page_header
from modules.analytics import dashboard_metrics


def _open_campaign(campaign_id: str) -> None:
    st.session_state["selected_campaign_id"] = campaign_id
    st.session_state["page_navigation"] = "Sending center"


def render(runtime: Runtime) -> None:
    page_header("Dashboard", "Your campaign priorities, recent activity, and next actions.")
    owner = active_owner(runtime)
    if owner is None:
        st.info("Sign in with Google to open your private workspace.")
        st.button(
            "Sign in with Google",
            on_click=navigate_to,
            args=("Gmail account",),
            type="primary",
        )
        return

    metrics = dashboard_metrics(runtime.database, owner)
    attention = metrics["failed"] + metrics["unknown"]
    columns = st.columns(4)
    columns[0].metric("Active campaigns", metrics["active"])
    columns[1].metric(
        "Awaiting send",
        metrics["pending"],
        help="Valid recipients still pending or currently sending.",
    )
    columns[2].metric(
        "Submitted to Gmail",
        metrics["sent"],
        help="Gmail accepted these messages for sending; this does not guarantee inbox delivery.",
    )
    columns[3].metric(
        "Follow-ups due",
        metrics["follow_ups_due"],
        help="Incomplete follow-ups due today or earlier.",
    )

    st.subheader("Quick actions")
    actions = st.columns(3)
    actions[0].button(
        "Create campaign",
        on_click=navigate_to,
        args=("Compose campaign",),
        type="primary",
        use_container_width=True,
    )
    actions[1].button(
        "Manage contacts",
        on_click=navigate_to,
        args=("Contacts",),
        use_container_width=True,
    )
    actions[2].button(
        "My applications",
        on_click=navigate_to,
        args=("My Applications",),
        use_container_width=True,
    )

    if attention:
        st.warning(
            f"{metrics['failed']:,} definite failure(s) and {metrics['unknown']:,} uncertain message(s) need review. "
            "Uncertain messages are not retried automatically."
        )
        st.button(
            "Review sending statuses",
            on_click=navigate_to,
            args=("Sending center",),
        )

    follow_ups = runtime.database.list_follow_ups(owner)
    today = date.today().isoformat()
    due_follow_ups = [item for item in follow_ups if str(item["due_at"])[:10] <= today]
    st.subheader("Pending follow-ups")
    if due_follow_ups:
        st.dataframe(
            [
                {
                    "Due": str(item["due_at"])[:10],
                    "Company": item["company_name"] or "—",
                    "Position": item["job_position"] or "—",
                    "Follow-up": item["note"] or "No note",
                }
                for item in due_follow_ups[:5]
            ],
            hide_index=True,
            use_container_width=True,
        )
        st.button(
            "Manage applications and follow-ups",
            on_click=navigate_to,
            args=("My Applications",),
        )
    else:
        st.caption("No follow-ups are due. Any upcoming reminders remain in My Applications.")

    st.subheader("Recent application activity")
    applications = runtime.database.list_applications(owner, limit=5)
    if applications:
        st.dataframe(
            [
                {
                    "Company": item["company_name"] or "—",
                    "Position": item["job_position"] or "—",
                    "Application date": item["application_date"],
                    "Application status": item["status"],
                    "Email status": item["email_status"],
                }
                for item in applications
            ],
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.caption("Application activity will appear here after you create a campaign or application record.")

    st.subheader("Recent campaigns")
    campaigns = runtime.database.list_campaigns(owner, limit=5)
    if not campaigns:
        st.info("Your campaign activity will appear here after you create a draft.")
    else:
        for campaign in campaigns:
            summary = runtime.database.campaign_summary(owner, campaign["id"])
            valid = sum(count for status, count in summary.items() if status != "skipped")
            sent = summary.get("sent", 0)
            processed = sent + summary.get("failed", 0) + summary.get("unknown", 0)
            progress = processed / valid if valid else 0.0
            skipped = summary.get("skipped", 0)
            with st.container(border=True):
                campaign_column, progress_column, action_column = st.columns([2.4, 4, 1])
                campaign_column.markdown(f"**{campaign['name']}**")
                campaign_column.caption(
                    f"{campaign['status'].title()} · Created {campaign['created_at'][:10]}"
                )
                progress_column.progress(
                    progress,
                    text=f"{processed:,} of {valid:,} valid recipients processed",
                )
                progress_column.caption(
                    f"{sent:,} submitted · "
                    f"{summary.get('pending', 0) + summary.get('sending', 0):,} pending · "
                    f"{summary.get('failed', 0):,} failed · {summary.get('unknown', 0):,} uncertain"
                )
                progress_column.caption(
                    f"{skipped:,} rows skipped (invalid, repeated, or blocked); skipped rows are not sent."
                )
                action_column.button(
                    "Open",
                    key=f"open_campaign_{campaign['id']}",
                    on_click=_open_campaign,
                    args=(campaign["id"],),
                    use_container_width=True,
                )
        st.caption(
            "Submitted means Gmail accepted the message, not that it reached the inbox. "
            "Uncertain messages are not proof of delivery and are never retried automatically."
        )

    with st.expander("More workspace statistics"):
        columns = st.columns(5)
        columns[0].metric("Campaigns", metrics["campaigns"])
        columns[1].metric("Total recipient rows", metrics["recipients"])
        columns[2].metric(
            "Duplicates skipped",
            metrics["duplicates"],
            help="Extra recipient rows skipped because an email appeared more than once in a campaign.",
        )
        columns[3].metric(
            "Previously used, blocked",
            metrics["blocked"],
            help="Recipient rows skipped for a prior submission or unresolved same-opportunity send. Counts rows, not distinct addresses.",
        )
        columns[4].metric("Invalid rows skipped", metrics["invalid"])
        columns = st.columns(4)
        columns[0].metric("Applications", metrics["applications"])
        columns[1].metric("Submitted applications", metrics["submitted_applications"])
        columns[2].metric("Pending responses", metrics["pending_responses"])
        columns[3].metric("Saved contacts", metrics["contacts"])
        columns = st.columns(3)
        columns[0].metric("Interviews", metrics["interviews"])
        columns[1].metric("Rejections", metrics["rejections"])
        columns[2].metric("Offers", metrics["offers"])
        columns = st.columns(3)
        columns[0].metric("Definite failures", metrics["failed"])
        columns[1].metric("Uncertain sends", metrics["unknown"])
        columns[2].metric("Skipped recipient rows", metrics["recipients"] - metrics["valid"])
