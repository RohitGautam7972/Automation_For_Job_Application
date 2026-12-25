from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from database.db import Database, DatabaseConnection, DatabaseRow
from modules.email_validator import normalize_email


APPLICATION_STATUSES = (
    "Interested",
    "Saved",
    "Draft",
    "Preparing",
    "Applied",
    "Email Sent",
    "Scheduled",
    "Submitted",
    "Recruiter Responded",
    "Response received",
    "Follow-up required",
    "Interview",
    "Assessment",
    "Rejected",
    "Withdrawn",
    "Offer received",
)
_ACTIVE_CAMPAIGN_STATUSES = {"queued", "processing", "paused"}
_ACTIVE_RECIPIENT_STATUSES = {"pending", "sending"}


@dataclass(frozen=True)
class DuplicateRecord:
    email: str
    uploaded_count: int
    campaign_name: str
    company_name: str
    job_position: str
    recruiter_email: str
    email_subject: str
    application_date: str
    email_status: str
    application_status: str
    same_opportunity: bool
    previously_used: bool
    blocked: bool
    requires_review: bool
    block_reason: str


@dataclass(frozen=True)
class DuplicateOccurrence:
    email: str
    uploaded_count: int
    previously_used: bool


@dataclass(frozen=True)
class DuplicateReport:
    total_uploaded: int
    unique_emails: int
    repeated_within_file: int
    previously_used_emails: tuple[str, ...]
    previously_used: tuple[DuplicateRecord, ...]
    duplicate_details: tuple[DuplicateRecord, ...]
    current_duplicates: tuple[DuplicateOccurrence, ...]
    new_eligible: tuple[str, ...]
    blocked_duplicates: tuple[str, ...]
    review_required: tuple[str, ...]
    invalid: tuple[str, ...]


def _same_opportunity(
    previous: DatabaseRow,
    company_name: str,
    job_position: str,
    job_link: str,
) -> bool:
    previous_link = str(previous["job_link"] or "").strip().casefold()
    current_link = job_link.strip().casefold()
    if previous_link and current_link:
        return previous_link == current_link
    company = company_name.strip().casefold()
    position = job_position.strip().casefold()
    previous_company = str(previous["company_name"] or "").strip().casefold()
    previous_position = str(previous["job_position"] or "").strip().casefold()
    if company and position and previous_company and previous_position:
        return previous_company == company and previous_position == position
    return True


def _opportunity_is_comparable(
    previous: DatabaseRow,
    company_name: str,
    job_position: str,
    job_link: str,
) -> bool:
    if str(previous["job_link"] or "").strip() and job_link.strip():
        return True
    return bool(
        company_name.strip()
        and job_position.strip()
        and str(previous["company_name"] or "").strip()
        and str(previous["job_position"] or "").strip()
    )


def _pending_send_is_active(row: DatabaseRow) -> bool:
    return (
        str(row["email_status"] or "").upper() == "PENDING"
        and str(row["campaign_status"] or "").lower() in _ACTIVE_CAMPAIGN_STATUSES
        and str(row["recipient_status"] or "").lower() in _ACTIVE_RECIPIENT_STATUSES
    )


def analyze_duplicates(
    database: Database,
    owner_email: str,
    recipients: Iterable[object],
    *,
    company_name: str = "",
    job_position: str = "",
    job_link: str = "",
    block_previously_contacted: bool | None = None,
    exclude_campaign_id: str | None = None,
    connection: DatabaseConnection | None = None,
) -> DuplicateReport:
    if block_previously_contacted is None:
        block_previously_contacted = database.block_previously_contacted(owner_email)
    values = [str(value).strip() for value in recipients if str(value).strip()]
    normalized_rows = [(raw, normalize_email(raw)) for raw in values]
    histories = database.application_histories(
        owner_email,
        (normalized for _, normalized in normalized_rows if normalized is not None),
        connection,
    )
    unique: list[str] = []
    counts: dict[str, int] = {}
    invalid: list[str] = []
    seen: set[str] = set()
    records: list[DuplicateRecord] = []
    blocked: list[str] = []
    review_required: list[str] = []
    for raw, normalized in normalized_rows:
        if normalized is None:
            invalid.append(raw)
            continue
        counts[normalized] = counts.get(normalized, 0) + 1
        if normalized in seen:
            continue
        seen.add(normalized)
        unique.append(normalized)
        history = histories.get(normalized, [])
        if exclude_campaign_id is not None:
            history = [row for row in history if row["campaign_id"] != exclude_campaign_id]
        if not history:
            continue
        same_opportunity_records = [
            row for row in history if _same_opportunity(row, company_name, job_position, job_link)
        ]
        same_submitted = any(
            str(row["email_status"]).upper() == "SUBMITTED" for row in same_opportunity_records
        )
        same_unresolved = any(
            str(row["email_status"] or "").upper() == "UNCERTAIN"
            or _pending_send_is_active(row)
            for row in same_opportunity_records
        )
        globally_blocked = block_previously_contacted and any(
            str(row["email_status"]).upper() == "SUBMITTED" for row in history
        )
        ambiguous_submission = False
        for row in history:
            row_same_opportunity = _same_opportunity(row, company_name, job_position, job_link)
            row_comparable = _opportunity_is_comparable(row, company_name, job_position, job_link)
            row_email_status = str(row["email_status"] or "").upper()
            row_submitted = row_same_opportunity and row_email_status == "SUBMITTED"
            row_active_pending = _pending_send_is_active(row)
            row_unresolved = row_same_opportunity and (
                row_email_status == "UNCERTAIN" or row_active_pending
            )
            row_requires_review = row_unresolved or (row_submitted and not row_comparable)
            ambiguous_submission = ambiguous_submission or (row_submitted and not row_comparable)
            records.append(
                DuplicateRecord(
                    normalized,
                    counts[normalized],
                    str(row["campaign_name"] or ""),
                    str(row["company_name"] or ""),
                    str(row["job_position"] or ""),
                    str(row["recruiter_email"] or ""),
                    str(row["email_subject"] or ""),
                    str(row["application_date"] or ""),
                    str(row["email_status"] or ""),
                    str(row["status"] or ""),
                    row_same_opportunity,
                    row_email_status in {"SUBMITTED", "UNCERTAIN", "FAILED"} or row_active_pending,
                    row_submitted or row_unresolved or globally_blocked,
                    row_requires_review,
                    (
                        "A prior submission exists but opportunity details are incomplete; review before proceeding."
                        if row_submitted and not row_comparable
                        else "Previously submitted for this opportunity."
                        if row_submitted
                        else "A previous send is pending or uncertain; reconcile it before sending again."
                        if row_unresolved
                        else "Previously submitted; duplicate blocking is enabled."
                        if globally_blocked
                        else "Previously used for a different opportunity."
                        if not row_same_opportunity
                        else "The prior campaign is an unsent draft; this address remains eligible."
                        if row_email_status == "PENDING"
                        else "The previous send failed; this address remains eligible."
                        if row_email_status == "FAILED"
                        else "This address has prior history but no active or successful send."
                    ),
                )
            )
        previously_submitted = any(str(row["email_status"]).upper() == "SUBMITTED" for row in history)
        if same_unresolved or ambiguous_submission:
            review_required.append(normalized)
        if (block_previously_contacted and previously_submitted) or same_submitted or same_unresolved:
            blocked.append(normalized)
    blocked_set = set(blocked)
    history_emails = {record.email for record in records}
    previous_emails = tuple(dict.fromkeys(record.email for record in records if record.previously_used))
    duplicate_details = list(records)
    duplicate_details.extend(
        DuplicateRecord(
            email=occurrence.email,
            uploaded_count=occurrence.uploaded_count,
            campaign_name="",
            company_name="",
            job_position="",
            recruiter_email="",
            email_subject="",
            application_date="",
            email_status="",
            application_status="",
            same_opportunity=False,
            previously_used=False,
            blocked=False,
            requires_review=False,
            block_reason="Repeated in this uploaded dataset.",
        )
        for occurrence in (
            DuplicateOccurrence(email, counts[email], False)
            for email in unique
            if counts[email] > 1 and email not in history_emails
        )
    )
    current_duplicates = tuple(
        DuplicateOccurrence(email, counts[email], email in previous_emails)
        for email in unique
        if counts[email] > 1
    )
    return DuplicateReport(
        total_uploaded=len(values),
        unique_emails=len(unique),
        repeated_within_file=sum(max(count - 1, 0) for count in counts.values()),
        previously_used_emails=previous_emails,
        previously_used=tuple(records),
        duplicate_details=tuple(duplicate_details),
        current_duplicates=current_duplicates,
        new_eligible=tuple(email for email in unique if email not in blocked_set),
        blocked_duplicates=tuple(dict.fromkeys(blocked)),
        review_required=tuple(dict.fromkeys(review_required)),
        invalid=tuple(invalid),
    )