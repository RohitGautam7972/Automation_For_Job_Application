from __future__ import annotations

import streamlit as st

from components.shared import Runtime, active_owner, page_header, render_campaign_data
from modules.gmail_sender import GmailApiError


@st.fragment(run_every="2s")
def render(runtime: Runtime) -> None:
    page_header("Sending center", "Control approved campaigns and monitor recipient-level progress.")
    owner = active_owner(runtime)
    if owner is None:
        st.info("Connect Gmail to send a campaign.")
        return
    campaigns = runtime.database.list_campaigns(owner)
    if not campaigns:
        st.info("Create a draft from Compose campaign to begin.")
        return
    options = {
        f"{row['name']} · {row['status']} · {row['created_at'][:16]}": row["id"] for row in campaigns
    }
    preferred = st.session_state.get("selected_campaign_id")
    labels = list(options)
    current_index = next((index for index, value in enumerate(options.values()) if value == preferred), 0)
    selected_label = st.selectbox("Campaign", labels, index=current_index)
    campaign_id = options[selected_label]
    st.session_state["selected_campaign_id"] = campaign_id
    campaign = runtime.database.get_campaign(owner, campaign_id)
    render_campaign_data(runtime, owner, campaign_id)
    st.markdown(f"**Sender:** {owner}  \n**Subject:** {campaign['subject']}")
    with st.expander("Review exact email body"):
        st.text(campaign["body"])

    status = campaign["status"]
    if status in {"draft", "paused", "stopped", "failed"}:
        confirmation = st.checkbox(
            "I approve sending the unchanged master email individually to every pending valid recipient.",
            key=f"approve_{campaign_id}",
        )
        if st.button("Start / resume campaign", type="primary", disabled=not confirmation):
            try:
                runtime.engine.start(owner, campaign_id)
            except (ValueError, LookupError) as error:
                st.error(str(error))
            else:
                st.success("Campaign processing started.")
                st.rerun()
    elif status in {"queued", "processing"}:
        controls = st.columns(2)
        if controls[0].button("Pause campaign"):
            try:
                runtime.engine.pause(owner, campaign_id)
            except ValueError as error:
                st.error(str(error))
            else:
                st.rerun()
        if controls[1].button("Stop campaign"):
            try:
                runtime.engine.stop(owner, campaign_id)
            except ValueError as error:
                st.error(str(error))
            else:
                st.rerun()

    recipients = runtime.database.list_recipients(owner, campaign_id)
    unknown = [row for row in recipients if row["status"] == "unknown"]
    failed = [row for row in recipients if row["status"] == "failed"]
    if unknown:
        st.warning(
            "Uncertain messages are not retried automatically. Gmail's search can be delayed; a missing result "
            "is not proof of non-delivery."
        )
        for row in unknown:
            with st.container(border=True):
                st.write(f"**{row['original_email']}** — {row['error_message'] or 'Delivery uncertain'}")
                if st.button("Reconcile with Gmail", key=f"reconcile_{row['id']}"):
                    try:
                        gmail_id = runtime_engine_sender(runtime, owner).find_message_id(row["gmail_message_id"])
                        runtime.manager.mark_reconciled(
                            owner, campaign_id, row["id"], gmail_id is not None, gmail_id
                        )
                    except (GmailApiError, ValueError, LookupError) as error:
                        st.error(str(error))
                    else:
                        if gmail_id is not None:
                            st.success("Gmail reports a matching message; marked as sent.")
                        else:
                            st.warning("No match found. This is not a guarantee that the recipient did not receive it.")
                        st.rerun()
                if row["reconciled_at"]:
                    st.caption(f"Last checked {row['reconciled_at']}.")
                    confirmed = st.checkbox(
                        "I understand Gmail search may lag; retrying could create a duplicate.",
                        key=f"retry_unknown_confirm_{row['id']}",
                    )
                    if st.button("Retry reconciled message", disabled=not confirmed, key=f"retry_unknown_{row['id']}"):
                        try:
                            runtime.manager.retry_reconciled_unknown(owner, campaign_id, row["id"])
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            st.rerun()

    if failed:
        with st.expander(f"Definite failures ({len(failed)})"):
            for row in failed:
                columns = st.columns([4, 1])
                columns[0].write(f"{row['original_email']}: {row['error_message']}")
                if columns[1].button("Retry", key=f"retry_failed_{row['id']}"):
                    runtime.manager.retry_failed(owner, campaign_id, row["id"])
                    st.rerun()

    st.subheader("Recipient status")
    st.dataframe(
        [
            {
                "Recipient": row["original_email"],
                "Status": row["status"].title(),
                "Attempts": row["attempt_count"],
                "Sent at": row["sent_at"] or "",
                "Error": row["error_message"] or "",
            }
            for row in recipients
        ],
        hide_index=True,
        use_container_width=True,
    )


def runtime_engine_sender(runtime: Runtime, owner_email: str):
    from components.shared import sender_for

    return sender_for(runtime, owner_email)
