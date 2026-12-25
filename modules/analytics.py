from __future__ import annotations

from database.db import Database


def dashboard_metrics(database: Database, owner_email: str) -> dict[str, int]:
    with database.session() as connection:
        row = connection.execute(
            """
            SELECT
                COUNT(DISTINCT c.id) AS campaigns,
                COUNT(r.id) AS recipients,
                SUM(CASE WHEN r.status <> 'skipped' THEN 1 ELSE 0 END) AS valid,
                SUM(CASE WHEN r.status = 'sent' THEN 1 ELSE 0 END) AS sent,
                SUM(CASE WHEN r.status IN ('pending', 'sending') THEN 1 ELSE 0 END) AS pending,
                SUM(CASE WHEN r.status = 'failed' THEN 1 ELSE 0 END) AS failed,
                SUM(CASE WHEN r.status = 'unknown' THEN 1 ELSE 0 END) AS unknown,
                SUM(CASE WHEN r.status = 'skipped' AND r.error_message LIKE 'Invalid%' THEN 1 ELSE 0 END) AS invalid,
                SUM(CASE WHEN r.status = 'skipped' AND r.error_message LIKE 'Duplicate%' THEN 1 ELSE 0 END) AS duplicates,
                SUM(CASE WHEN r.status = 'skipped' AND r.error_message LIKE 'Previously%' THEN 1 ELSE 0 END) AS blocked,
                COUNT(DISTINCT CASE WHEN c.status IN ('queued', 'processing', 'paused') THEN c.id END) AS active
            FROM campaigns c
            LEFT JOIN campaign_recipients r ON r.campaign_id = c.id
            WHERE c.owner_email = ?
            """,
            (owner_email,),
        ).fetchone()
        contacts = connection.execute(
            "SELECT COUNT(*) AS total FROM contacts WHERE owner_email = ?", (owner_email,)
        ).fetchone()["total"]
        applications = connection.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN email_status = 'SUBMITTED' THEN 1 ELSE 0 END) AS submitted,
                SUM(CASE WHEN status IN ('Submitted', 'Response received', 'Follow-up required') THEN 1 ELSE 0 END) AS pending_responses,
                SUM(CASE WHEN status = 'Interview' THEN 1 ELSE 0 END) AS interviews,
                SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejections,
                SUM(CASE WHEN status = 'Offer received' THEN 1 ELSE 0 END) AS offers
            FROM applications WHERE owner_email = ?
            """,
            (owner_email,),
        ).fetchone()
        follow_ups_due = connection.execute(
            """
            SELECT COUNT(*) AS total FROM application_follow_ups
            WHERE completed_at IS NULL AND substr(due_at, 1, 10) <= CAST(CURRENT_DATE AS TEXT)
              AND application_id IN (SELECT id FROM applications WHERE owner_email = ?)
            """,
            (owner_email,),
        ).fetchone()["total"]
    return {
        key: int(row[key] or 0)
        for key in (
            "campaigns", "recipients", "valid", "sent", "pending", "failed", "unknown",
            "invalid", "duplicates", "blocked", "active",
        )
    } | {
        "contacts": int(contacts),
        "applications": int(applications["total"] or 0),
        "submitted_applications": int(applications["submitted"] or 0),
        "pending_responses": int(applications["pending_responses"] or 0),
        "follow_ups_due": int(follow_ups_due),
        "interviews": int(applications["interviews"] or 0),
        "rejections": int(applications["rejections"] or 0),
        "offers": int(applications["offers"] or 0),
    }
