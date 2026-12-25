from __future__ import annotations

import streamlit as st

from components.shared import Runtime, active_owner, page_header, rows_as_csv


def render(runtime: Runtime) -> None:
    page_header("Campaign history", "Find past campaigns, review outcomes, and export recipient reports.")
    owner = active_owner(runtime)
    if owner is None:
        st.info("Connect Gmail to view campaign history.")
        return
    campaigns = runtime.database.list_campaigns(owner)
    if not campaigns:
        st.info("No campaigns have been created.")
        return

    search_column, status_column = st.columns([2, 1])
    search_text = search_column.text_input("Search campaigns", placeholder="Search by campaign name")
    filter_status = status_column.selectbox(
        "Status",
        ["All"] + sorted({row["status"].title() for row in campaigns}),
    )
    visible = [
        row
        for row in campaigns
        if (filter_status == "All" or row["status"].title() == filter_status)
        and search_text.casefold() in row["name"].casefold()
    ]
    if not visible:
        st.info("No campaigns match the current search and filter.")
        return
    st.dataframe(
        [
            {
                "Campaign": row["name"],
                "Status": row["status"].title(),
                "Created": row["created_at"],
                "Started": row["started_at"] or "",
                "Completed": row["completed_at"] or "",
                "Sent": runtime.database.campaign_summary(owner, row["id"]).get("sent", 0),
            }
            for row in visible
        ],
        hide_index=True,
        use_container_width=True,
    )
    choices = {f"{row['name']} · {row['created_at'][:16]} · {row['status']}": row["id"] for row in visible}
    label = st.selectbox("Open campaign report", list(choices))
    campaign_id = choices[label]
    st.session_state["selected_campaign_id"] = campaign_id
    campaign = runtime.database.get_campaign(owner, campaign_id)
    st.markdown(f"**Subject:** {campaign['subject']}")
    with st.expander("View exact master email"):
        st.text(campaign["body"])
    recipients = runtime.database.campaign_recipients_for_export(owner, campaign_id)
    st.download_button(
        "Export recipient report (CSV)",
        rows_as_csv(recipients),
        file_name=f"mailpilot-{campaign_id[:8]}-report.csv",
        mime="text/csv",
    )
    confirm_delete = st.checkbox(
        "I understand this permanently deletes this campaign and its recipient history.",
        key=f"confirm_delete_{campaign_id}",
    )
    if st.button(
        "Delete campaign",
        type="secondary",
        disabled=not confirm_delete,
    ):
        if campaign["status"] in {"queued", "processing", "paused"} or any(
            row["status"] == "sending" for row in recipients
        ):
            st.error("Stop the campaign and wait for any in-flight send to finish before deleting it.")
        else:
            runtime.database.delete_campaign(owner, campaign_id)
            st.session_state.pop("selected_campaign_id", None)
            st.success("Campaign data deleted.")
            st.rerun()
