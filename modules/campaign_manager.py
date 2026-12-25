from __future__ import annotations

import uuid
from email.utils import make_msgid
from typing import Iterable

from database.db import Database, utc_now
from modules.application_manager import analyze_duplicates
from modules.email_validator import normalize_email

CAMPAIGN_STATUSES = {"draft", "queued", "processing", "paused", "stopped", "completed", "failed"}


class CampaignManager:
    def __init__(self, database: Database):
        self.database = database

    def create_campaign(
        self,
        owner_email: str,
        name: str,
        subject: str,
        body: str,
        recipients: Iterable[object],
        delay_seconds: float,
        max_recipients: int,
        *,
        company_name: str = "",
        job_position: str = "",
        job_location: str = "",
        recruiter_name: str = "",
        recruiter_email: str = "",
        application_method: str = "Email",
        resume_used: str = "",
        resume_id: str | None = None,
        job_link: str = "",
        blocked_recipients: Iterable[str] = (),
    ) -> str:
        campaign_name = name.strip()
        if not campaign_name or not subject.strip() or not body.strip():
            raise ValueError("Campaign name, subject, and email body are required.")
        selected_resume = None
        if resume_id is not None:
            selected_resume = self.database.get_resume(owner_email, resume_id)
            if selected_resume is None:
                raise LookupError("The selected resume is not available for this account.")
            if not resume_used.strip():
                resume_used = str(selected_resume["display_name"])
        rows = [str(value).strip() for value in recipients if str(value).strip()]
        if not rows:
            raise ValueError("Import at least one recipient before creating a campaign.")
        if len(rows) > max_recipients:
            raise ValueError(f"A campaign cannot exceed {max_recipients:,} recipient rows.")

        campaign_id = str(uuid.uuid4())
        now = utc_now()
        if not any(normalize_email(raw) is not None for raw in rows):
            raise ValueError("There are no valid, unique email recipients to send to.")
        blocked = {str(value).strip().casefold() for value in blocked_recipients}
        block_policy = self.database.block_previously_contacted(owner_email)

        with self.database.transaction() as connection:
            current_report = analyze_duplicates(
                self.database,
                owner_email,
                rows,
                company_name=company_name,
                job_position=job_position,
                job_link=job_link,
                block_previously_contacted=block_policy,
                connection=connection,
            )
            blocked.update(current_report.blocked_duplicates)
            seen: set[str] = set()
            prepared: list[tuple[str, str, str, str, str | None]] = []
            for raw in rows:
                normalized = normalize_email(raw)
                if normalized is None:
                    status, error, stored_normalized = "skipped", "Invalid email address.", ""
                elif normalized in seen:
                    status, error, stored_normalized = "skipped", "Duplicate address in this campaign.", normalized
                else:
                    seen.add(normalized)
                    if normalized.casefold() in blocked:
                        status, error, stored_normalized = (
                            "skipped",
                            "Previously contacted or an earlier send requires review.",
                            normalized,
                        )
                    else:
                        status, error, stored_normalized = "pending", None, normalized
                prepared.append((raw, stored_normalized, status, make_msgid(domain="mailpilot.local"), error))

            connection.execute(
                """
                INSERT INTO campaigns(id, owner_email, name, subject, body, status, delay_seconds, created_at)
                VALUES (?, ?, ?, ?, ?, 'draft', ?, ?)
                """,
                (campaign_id, owner_email, campaign_name, subject, body, max(0.0, delay_seconds), now),
            )
            for raw, normalized, status, message_id, error in prepared:
                result = connection.execute(
                    """
                    INSERT INTO campaign_recipients(
                        campaign_id, original_email, normalized_email, status, gmail_message_id, error_message
                    ) VALUES (?, ?, ?, ?, ?, ?) RETURNING id
                    """,
                    (campaign_id, raw, normalized, status, message_id, error),
                )
                recipient_id = int(result.fetchone()["id"])
                if normalized and status == "pending":
                    application_id = self.database.create_application(
                        owner_email,
                        campaign_id,
                        recipient_id,
                        company_name=company_name,
                        job_position=job_position,
                        job_location=job_location,
                        recruiter_name=recruiter_name,
                        recruiter_email=normalized,
                        application_method=application_method,
                        email_subject=subject,
                        resume_used=resume_used,
                        resume_id=resume_id,
                        job_link=job_link,
                        connection=connection,
                    )
                    connection.execute(
                        "UPDATE campaign_recipients SET application_id = ? WHERE id = ?",
                        (application_id, recipient_id),
                    )
        return campaign_id

    def start_or_resume(self, owner_email: str, campaign_id: str) -> None:
        with self.database.transaction() as connection:
            campaign = connection.execute(
                "SELECT status FROM campaigns WHERE id = ? AND owner_email = ?",
                (campaign_id, owner_email),
            ).fetchone()
            if campaign is None:
                raise LookupError("Campaign not found.")
            if campaign["status"] not in {"draft", "paused", "stopped", "queued", "failed"}:
                raise ValueError(f"Campaign cannot be started from status '{campaign['status']}'.")
            active = connection.execute(
                """
                SELECT name FROM campaigns
                WHERE owner_email = ? AND id <> ? AND status IN ('queued', 'processing', 'paused')
                LIMIT 1
                """,
                (owner_email, campaign_id),
            ).fetchone()
            if active is not None:
                raise ValueError(f"Finish or stop the active campaign '{active['name']}' before starting another.")
            pending_rows = connection.execute(
                """
                SELECT r.id, r.normalized_email, a.company_name, a.job_position, a.job_link
                FROM campaign_recipients r
                LEFT JOIN applications a ON a.id = r.application_id
                WHERE r.campaign_id = ? AND r.status = 'pending'
                """,
                (campaign_id,),
            ).fetchall()
            if not pending_rows:
                raise ValueError("There are no pending recipients. Reconcile or retry eligible recipients first.")
            block_policy = self.database.block_previously_contacted(owner_email)
            for recipient in pending_rows:
                report = analyze_duplicates(
                    self.database,
                    owner_email,
                    [recipient["normalized_email"]],
                    company_name=recipient["company_name"] or "",
                    job_position=recipient["job_position"] or "",
                    job_link=recipient["job_link"] or "",
                    block_previously_contacted=block_policy,
                    exclude_campaign_id=campaign_id,
                    connection=connection,
                )
                if report.blocked_duplicates:
                    raise ValueError(
                        "A recipient now has a previously submitted, pending, or uncertain same-opportunity "
                        "record. Review its history and reconcile any uncertain send before starting this campaign."
                    )
            connection.execute(
                "UPDATE campaigns SET status = 'queued', started_at = COALESCE(started_at, ?) WHERE id = ?",
                (utc_now(), campaign_id),
            )
            now = utc_now()
            application_rows = connection.execute(
                """
                SELECT a.id FROM applications a
                JOIN campaign_recipients r ON r.application_id = a.id
                WHERE r.campaign_id = ? AND r.status = 'pending' AND a.status = 'Draft'
                """,
                (campaign_id,),
            ).fetchall()
            connection.executemany(
                "UPDATE applications SET status = 'Scheduled', updated_at = ? WHERE id = ?",
                [(now, row["id"]) for row in application_rows],
            )
            connection.executemany(
                """
                INSERT INTO application_events(application_id, event_type, status, note, occurred_at)
                VALUES (?, 'status_changed', 'Scheduled', '', ?)
                """,
                [(row["id"], now) for row in application_rows],
            )

    def set_campaign_status(self, owner_email: str, campaign_id: str, status: str) -> None:
        if status not in CAMPAIGN_STATUSES:
            raise ValueError("Invalid campaign status.")
        with self.database.transaction() as connection:
            result = connection.execute(
                """
                UPDATE campaigns SET status = ?,
                    completed_at = CASE WHEN ? IN ('completed','stopped','failed') THEN ? ELSE NULL END,
                    error_message = CASE WHEN ? = 'failed' THEN error_message ELSE NULL END
                WHERE id = ? AND owner_email = ?
                """,
                (status, status, utc_now(), status, campaign_id, owner_email),
            )
            if result.rowcount != 1:
                raise LookupError("Campaign not found.")

    def transition_campaign_status(
        self, owner_email: str, campaign_id: str, expected: str, status: str
    ) -> bool:
        if status not in CAMPAIGN_STATUSES:
            raise ValueError("Invalid campaign status.")
        with self.database.transaction() as connection:
            result = connection.execute(
                """
                UPDATE campaigns SET status = ?,
                    completed_at = CASE WHEN ? IN ('completed','stopped','failed') THEN ? ELSE NULL END,
                    error_message = CASE WHEN ? = 'failed' THEN error_message ELSE NULL END
                WHERE id = ? AND owner_email = ? AND status = ?
                """,
                (status, status, utc_now(), status, campaign_id, owner_email, expected),
            )
            return result.rowcount == 1

    def begin_attempt(self, owner_email: str, campaign_id: str, recipient_id: int) -> int:
        now = utc_now()
        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT r.attempt_count FROM campaign_recipients r
                JOIN campaigns c ON c.id = r.campaign_id
                WHERE r.id = ? AND c.id = ? AND c.owner_email = ? AND r.status = 'pending'
                """,
                (recipient_id, campaign_id, owner_email),
            ).fetchone()
            if row is None:
                raise ValueError("Recipient is no longer pending.")
            attempt = int(row["attempt_count"]) + 1
            result = connection.execute(
                """
                UPDATE campaign_recipients SET status = 'sending', attempt_count = ?, last_attempt_at = ?,
                    error_message = NULL, reconciled_at = NULL WHERE id = ? AND status = 'pending'
                """,
                (attempt, now, recipient_id),
            )
            if result.rowcount != 1:
                raise ValueError("Recipient is no longer pending.")
            connection.execute(
                """
                INSERT INTO sending_logs(campaign_id, recipient_id, attempt_number, status, timestamp)
                VALUES (?, ?, ?, 'sending', ?)
                """,
                (campaign_id, recipient_id, attempt, now),
            )
        return attempt

    def finish_attempt(
        self,
        owner_email: str,
        campaign_id: str,
        recipient_id: int,
        attempt: int,
        status: str,
        error: str | None = None,
        gmail_message_id: str | None = None,
    ) -> None:
        if status not in {"sent", "failed", "unknown", "pending"}:
            raise ValueError("Invalid recipient result status.")
        now = utc_now()
        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM campaign_recipients r JOIN campaigns c ON c.id = r.campaign_id
                WHERE r.id = ? AND c.id = ? AND c.owner_email = ?
                """,
                (recipient_id, campaign_id, owner_email),
            ).fetchone()
            if row is None:
                raise LookupError("Campaign recipient not found.")
            connection.execute(
                """
                UPDATE campaign_recipients SET status = ?, error_message = ?, sent_at = ?,
                    reconciled_at = NULL WHERE id = ?
                """,
                (status, error, now if status == "sent" else None, recipient_id),
            )
            connection.execute(
                """
                UPDATE sending_logs SET status = ?, error_details = ?
                WHERE campaign_id = ? AND recipient_id = ? AND attempt_number = ?
                """,
                (status, error, campaign_id, recipient_id, attempt),
            )
            if gmail_message_id:
                connection.execute(
                    "UPDATE campaign_recipients SET gmail_message_id = ? WHERE id = ?",
                    (gmail_message_id, recipient_id),
                )

    def mark_reconciled(
        self,
        owner_email: str,
        campaign_id: str,
        recipient_id: int,
        found: bool,
        gmail_message_id: str | None = None,
    ) -> None:
        now = utc_now()
        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT 1 FROM campaign_recipients r JOIN campaigns c ON c.id = r.campaign_id
                WHERE r.id = ? AND c.id = ? AND c.owner_email = ? AND r.status = 'unknown'
                """,
                (recipient_id, campaign_id, owner_email),
            ).fetchone()
            if row is None:
                raise ValueError("Only uncertain messages can be reconciled.")
            if found:
                connection.execute(
                    """
                    UPDATE campaign_recipients SET status = 'sent', sent_at = ?, reconciled_at = ?,
                        error_message = NULL WHERE id = ?
                    """,
                    (now, now, recipient_id),
                )
                if gmail_message_id:
                    connection.execute(
                        "UPDATE campaign_recipients SET gmail_message_id = ? WHERE id = ?",
                        (gmail_message_id, recipient_id),
                    )
                final_status = "sent"
            else:
                connection.execute(
                    "UPDATE campaign_recipients SET reconciled_at = ?, error_message = ? WHERE id = ?",
                    (now, "No matching message found; delivery is still not guaranteed.", recipient_id),
                )
                final_status = "unknown"
            connection.execute(
                """
                UPDATE sending_logs SET status = ?, error_details = ?
                WHERE id = (
                    SELECT id FROM sending_logs WHERE campaign_id = ? AND recipient_id = ?
                    ORDER BY attempt_number DESC LIMIT 1
                )
                """,
                (final_status, None if found else "No matching message found; delivery is still not guaranteed.",
                 campaign_id, recipient_id),
            )

    def retry_reconciled_unknown(self, owner_email: str, campaign_id: str, recipient_id: int) -> None:
        with self.database.transaction() as connection:
            result = connection.execute(
                """
                UPDATE campaign_recipients SET status = 'pending', error_message = NULL, reconciled_at = NULL
                WHERE id = ? AND campaign_id = ? AND status = 'unknown' AND reconciled_at IS NOT NULL
                    AND EXISTS (SELECT 1 FROM campaigns WHERE id = ? AND owner_email = ?)
                """,
                (recipient_id, campaign_id, campaign_id, owner_email),
            )
            if result.rowcount != 1:
                raise ValueError("Reconcile this uncertain message with Gmail before retrying it.")
            connection.execute(
                "UPDATE campaigns SET status = 'paused', completed_at = NULL, error_message = NULL WHERE id = ?",
                (campaign_id,),
            )

    def retry_failed(self, owner_email: str, campaign_id: str, recipient_id: int) -> None:
        with self.database.transaction() as connection:
            result = connection.execute(
                """
                UPDATE campaign_recipients SET status = 'pending', error_message = NULL
                WHERE id = ? AND campaign_id = ? AND status = 'failed'
                    AND EXISTS (SELECT 1 FROM campaigns WHERE id = ? AND owner_email = ?)
                """,
                (recipient_id, campaign_id, campaign_id, owner_email),
            )
            if result.rowcount != 1:
                raise ValueError("Only a definite failed message can be retried this way.")
            connection.execute(
                "UPDATE campaigns SET status = 'paused', completed_at = NULL, error_message = NULL WHERE id = ?",
                (campaign_id,),
            )

    def recover_interrupted(self) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """
                UPDATE campaign_recipients SET status = 'unknown',
                    error_message = 'Application restarted during sending; reconcile with Gmail before retrying.'
                WHERE status = 'sending'
                """
            )
            connection.execute(
                """
                UPDATE sending_logs SET status = 'unknown',
                    error_details = 'Application restarted during sending; reconcile with Gmail before retrying.'
                WHERE status = 'sending'
                """
            )
            connection.execute(
                """
                UPDATE campaigns SET status = 'paused'
                WHERE status IN ('queued', 'processing')
                """
            )
