from __future__ import annotations

import threading
import time
from collections.abc import Callable

from database.db import Database, DatabaseRow
from modules.campaign_manager import CampaignManager
from modules.gmail_sender import GmailApiError, MessageSender
from modules.resume_storage import load_resume_attachment


_active_lock = threading.Lock()
_active_campaigns: set[str] = set()


class ResumeAttachmentError(RuntimeError):
    pass


class SendingEngine:
    def __init__(
        self,
        database: Database,
        manager: CampaignManager,
        sender_factory: Callable[[str], MessageSender],
    ):
        self.database = database
        self.manager = manager
        self.sender_factory = sender_factory

    def start(self, owner_email: str, campaign_id: str) -> None:
        with _active_lock:
            self.manager.start_or_resume(owner_email, campaign_id)
            if campaign_id in _active_campaigns:
                return
            _active_campaigns.add(campaign_id)
        worker = threading.Thread(
            target=self._run,
            args=(owner_email, campaign_id),
            name=f"mailpilot-{campaign_id[:8]}",
            daemon=True,
        )
        worker.start()

    def pause(self, owner_email: str, campaign_id: str) -> None:
        campaign = self.database.get_campaign(owner_email, campaign_id)
        if campaign is None or campaign["status"] not in {"queued", "processing"}:
            raise ValueError("Only a running campaign can be paused.")
        if not self.manager.transition_campaign_status(owner_email, campaign_id, campaign["status"], "paused"):
            raise ValueError("Campaign state changed. Refresh and try again.")

    def stop(self, owner_email: str, campaign_id: str) -> None:
        campaign = self.database.get_campaign(owner_email, campaign_id)
        if campaign is None or campaign["status"] not in {"queued", "processing", "paused"}:
            raise ValueError("Only an active campaign can be stopped.")
        if not self.manager.transition_campaign_status(owner_email, campaign_id, campaign["status"], "stopped"):
            raise ValueError("Campaign state changed. Refresh and try again.")

    def _run(self, owner_email: str, campaign_id: str) -> None:
        try:
            sender = self.sender_factory(owner_email)
            while True:
                campaign = self.database.get_campaign(owner_email, campaign_id)
                if campaign is None or campaign["status"] in {"stopped", "completed", "failed"}:
                    return
                if campaign["status"] == "paused":
                    time.sleep(0.25)
                    continue
                if campaign["status"] == "queued":
                    self.manager.transition_campaign_status(
                        owner_email, campaign_id, "queued", "processing"
                    )
                    continue

                recipients = self.database.list_recipients(owner_email, campaign_id)
                recipient = next((row for row in recipients if row["status"] == "pending"), None)
                if recipient is None:
                    self.manager.set_campaign_status(owner_email, campaign_id, "completed")
                    return
                self._send_one(sender, campaign, recipient, owner_email)
                if float(campaign["delay_seconds"]) > 0:
                    self._interruptible_delay(owner_email, campaign_id, float(campaign["delay_seconds"]))
        except Exception as error:
            error_message = (
                str(error)
                if isinstance(error, ResumeAttachmentError)
                else "Sending worker stopped unexpectedly. Review campaign history before continuing."
            )
            with self.database.transaction() as connection:
                connection.execute(
                    """
                    UPDATE campaigns SET status = 'failed', completed_at = ?, error_message = ?
                    WHERE id = ? AND owner_email = ?
                    """,
                    (
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        error_message,
                        campaign_id,
                        owner_email,
                    ),
                )
        finally:
            with _active_lock:
                _active_campaigns.discard(campaign_id)

    def _send_one(
        self, sender: MessageSender, campaign: DatabaseRow, recipient: DatabaseRow, owner_email: str
    ) -> None:
        campaign_id = campaign["id"]
        recipient_id = int(recipient["id"])
        attachment = None
        application_id = recipient["application_id"]
        if application_id:
            application = self.database.get_application(owner_email, str(application_id))
            resume_id = application["resume_id"] if application is not None else None
            if resume_id:
                try:
                    attachment = load_resume_attachment(self.database, owner_email, str(resume_id))
                except (LookupError, OSError, ValueError) as error:
                    raise ResumeAttachmentError(
                        f"Campaign stopped before sending because its selected resume could not be attached: {error}"
                    ) from error
        attempt = self.manager.begin_attempt(owner_email, campaign_id, recipient_id)
        try:
            if attachment is None:
                gmail_id = sender.send(
                    recipient["normalized_email"],
                    campaign["subject"],
                    campaign["body"],
                    recipient["gmail_message_id"],
                )
            else:
                gmail_id = sender.send(
                    recipient["normalized_email"],
                    campaign["subject"],
                    campaign["body"],
                    recipient["gmail_message_id"],
                    attachment=attachment,
                )
        except GmailApiError as error:
            self._handle_api_error(sender, campaign_id, recipient, attempt, owner_email, error)
            return
        except Exception:
            self.manager.finish_attempt(
                owner_email,
                campaign_id,
                recipient_id,
                attempt,
                "unknown",
                "Unexpected send error. Reconcile this message with Gmail before retrying.",
            )
            if recipient["application_id"]:
                self.database.update_application_email_status(
                    owner_email,
                    recipient["application_id"],
                    "UNCERTAIN",
                    "Unexpected send error; reconcile with Gmail before retrying.",
                )
            return
        self.manager.finish_attempt(
            owner_email, campaign_id, recipient_id, attempt, "sent", gmail_message_id=gmail_id
        )
        if recipient["application_id"]:
            self.database.update_application_email_status(
                owner_email,
                recipient["application_id"], "SUBMITTED", "Gmail accepted the message."
            )
            self.database.update_application_status(
                owner_email, recipient["application_id"], "Submitted", "Email submitted to Gmail."
            )

    def _handle_api_error(
        self,
        sender: MessageSender,
        campaign_id: str,
        recipient: DatabaseRow,
        attempt: int,
        owner_email: str,
        error: GmailApiError,
    ) -> None:
        recipient_id = int(recipient["id"])
        message_id = recipient["gmail_message_id"]
        found_message_id: str | None = None
        reconciliation_failed = False
        if error.uncertain or error.retryable:
            try:
                found_message_id = sender.find_message_id(message_id)
            except GmailApiError:
                reconciliation_failed = True

        if found_message_id:
            self.manager.finish_attempt(
                owner_email, campaign_id, recipient_id, attempt, "sent",
                gmail_message_id=found_message_id,
            )
            if recipient["application_id"]:
                self.database.update_application_email_status(
                    owner_email,
                    recipient["application_id"], "SUBMITTED", "Gmail confirmed the message in Sent."
                )
                self.database.update_application_status(
                    owner_email, recipient["application_id"], "Submitted", "Gmail confirmed submission."
                )
            return
        if reconciliation_failed:
            self.manager.finish_attempt(
                owner_email,
                campaign_id,
                recipient_id,
                attempt,
                "unknown",
                "Gmail could not confirm whether it accepted this message. Reconcile before retrying.",
            )
            if recipient["application_id"]:
                self.database.update_application_email_status(
                    owner_email,
                    recipient["application_id"],
                    "UNCERTAIN",
                    "Gmail could not confirm whether it accepted this message.",
                )
            return
        if error.status_code == 429 and found_message_id is None and attempt < 3:
            self.manager.finish_attempt(
                owner_email, campaign_id, recipient_id, attempt, "pending",
                "Gmail rate limited the request; safe retry scheduled after reconciliation.",
            )
            time.sleep(min(2**attempt, 8))
            return
        if error.uncertain or (error.retryable and found_message_id is None):
            status = "unknown"
            explanation = "Gmail's acceptance could not be confirmed. Reconcile before retrying."
        else:
            status = "failed"
            explanation = str(error)
        self.manager.finish_attempt(
            owner_email, campaign_id, recipient_id, attempt, status, explanation
        )
        if recipient["application_id"]:
            if status == "unknown":
                email_status = "UNCERTAIN"
            elif status == "failed":
                email_status = "FAILED"
            else:
                email_status = "PENDING"
            self.database.update_application_email_status(
                owner_email,
                recipient["application_id"], email_status, explanation
            )

    def _interruptible_delay(self, owner_email: str, campaign_id: str, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            campaign = self.database.get_campaign(owner_email, campaign_id)
            if campaign is None or campaign["status"] in {"paused", "stopped"}:
                return
            time.sleep(min(0.25, remaining))
