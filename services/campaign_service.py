from __future__ import annotations

from database.db import Database
from modules.campaign_manager import CampaignManager
from modules.contact_manager import ContactReport, review_contacts
from modules.sending_engine import SendingEngine


class CampaignService:
    def __init__(self, database: Database, manager: CampaignManager, engine: SendingEngine):
        self.database = database
        self.manager = manager
        self.engine = engine

    def create(self, owner_email: str, name: str, subject: str, body: str, recipients: tuple[str, ...],
               delay_seconds: float, max_recipients: int) -> str:
        return self.manager.create_campaign(
            owner_email, name, subject, body, recipients, delay_seconds, max_recipients
        )

    @staticmethod
    def review(recipients: tuple[str, ...]) -> ContactReport:
        return review_contacts(recipients)
