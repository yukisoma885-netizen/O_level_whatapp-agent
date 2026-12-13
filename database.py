"""
Google Sheets database module for Ralph's anti-duplicate memory.
Uses gspread with service account authentication.
"""

import os
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
from typing import Optional, Dict, List
import logging

logger = logging.getLogger(__name__)

# Google Sheets scopes
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly"
]

# Sheet column headers
HEADERS = [
    "phone_number",
    "name",
    "group_name",
    "group_id",
    "status",
    "step",
    "first_contact_date",
    "last_contact_date",
    "reply_date",
    "language",
    "notes"
]

# Valid statuses
VALID_STATUSES = [
    "ignored_admin",
    "contacted_step1",
    "replied",
    "link_sent",
    "declined",
    "joined"
]

class SheetsDatabase:
    """Manages the Google Sheets database for prospection tracking."""
    
    def __init__(self, credentials_path: str, spreadsheet_name: str = "Ralph_GCE_Prospection_DB"):
        self.credentials_path = credentials_path
        self.spreadsheet_name = spreadsheet_name
        self._client = None
        self._sheet = None
        self._initialize()
    
    def _initialize(self):
        """Initialize Google Sheets client and open/create spreadsheet."""
        try:
            creds = Credentials.from_service_account_file(
                self.credentials_path, scopes=SCOPES
            )
            self._client = gspread.authorize(creds)
            
            # Try to open existing spreadsheet
            try:
                spreadsheet = self._client.open(self.spreadsheet_name)
            except gspread.SpreadsheetNotFound:
                # Create new spreadsheet
                spreadsheet = self._client.create(self.spreadsheet_name)
                logger.info(f"Created new spreadsheet: {self.spreadsheet_name}")
            
            # Get first worksheet or create it
            try:
                self._sheet = spreadsheet.sheet1
            except Exception:
                self._sheet = spreadsheet.add_worksheet(title="Prospection", rows=10000, cols=len(HEADERS))
            
            # Ensure headers exist
            self._ensure_headers()
            
        except Exception as e:
            logger.error(f"Failed to initialize Google Sheets: {e}")
            raise
    
    def _ensure_headers(self):
        """Ensure the first row has correct headers."""
        try:
            first_row = self._sheet.row_values(1)
            if not first_row or first_row != HEADERS:
                self._sheet.update('A1', [HEADERS])
                logger.info("Initialized sheet headers")
        except Exception as e:
            logger.error(f"Failed to ensure headers: {e}")
    
    def _get_all_records(self) -> List[Dict]:
        """Get all records from the sheet."""
        try:
            return self._sheet.get_all_records()
        except Exception as e:
            logger.error(f"Failed to get records: {e}")
            return []
    
    def contact_exists(self, phone_number: str) -> bool:
        """Check if a contact already exists in the database."""
        records = self._get_all_records()
        for record in records:
            if record.get("phone_number") == phone_number:
                return True
        return False
    
    def get_contact(self, phone_number: str) -> Optional[Dict]:
        """Get a contact's full record by phone number."""
        records = self._get_all_records()
        for record in records:
            if record.get("phone_number") == phone_number:
                return record
        return None
    
    def get_contact_status(self, phone_number: str) -> Optional[str]:
        """Get the current status of a contact."""
        contact = self.get_contact(phone_number)
        if contact:
            return contact.get("status")
        return None
    
    def add_contact(
        self,
        phone_number: str,
        name: str = "",
        group_name: str = "",
        group_id: str = "",
        status: str = "contacted_step1",
        step: int = 1,
        language: str = "fr",
        notes: str = ""
    ) -> bool:
        """Add a new contact to the database."""
        if self.contact_exists(phone_number):
            logger.warning(f"Contact {phone_number} already exists")
            return False
        
        if status not in VALID_STATUSES:
            logger.error(f"Invalid status: {status}")
            return False
        
        now = datetime.now().isoformat()
        row = [
            phone_number,
            name,
            group_name,
            group_id,
            status,
            step,
            now,  # first_contact_date
            now,  # last_contact_date
            "",   # reply_date
            language,
            notes
        ]
        
        try:
            self._sheet.append_row(row)
            logger.info(f"Added contact: {phone_number} with status {status}")
            return True
        except Exception as e:
            logger.error(f"Failed to add contact: {e}")
            return False
    
    def update_contact(
        self,
        phone_number: str,
        status: Optional[str] = None,
        step: Optional[int] = None,
        language: Optional[str] = None,
        notes: Optional[str] = None
    ) -> bool:
        """Update an existing contact's record."""
        records = self._get_all_records()
        row_index = None
        
        for i, record in enumerate(records):
            if record.get("phone_number") == phone_number:
                row_index = i + 2  # +2 because 1-based index and header row
                break
        
        if row_index is None:
            logger.warning(f"Contact {phone_number} not found for update")
            return False
        
        updates = []
        now = datetime.now().isoformat()
        
        if status is not None:
            if status not in VALID_STATUSES:
                logger.error(f"Invalid status: {status}")
                return False
            updates.append({"range": f"E{row_index}", "values": [[status]]})
        
        if step is not None:
            updates.append({"range": f"F{row_index}", "values": [[step]]})
        
        # Always update last_contact_date
        updates.append({"range": f"H{row_index}", "values": [[now]]})
        
        if status == "replied":
            updates.append({"range": f"I{row_index}", "values": [[now]]})
        
        if language is not None:
            updates.append({"range": f"J{row_index}", "values": [[language]]})
        
        if notes is not None:
            updates.append({"range": f"K{row_index}", "values": [[notes]]})
        
        try:
            self._sheet.batch_update(updates)
            logger.info(f"Updated contact: {phone_number}")
            return True
        except Exception as e:
            logger.error(f"Failed to update contact: {e}")
            return False
    
    def mark_as_replied(self, phone_number: str, language: str = "fr") -> bool:
        """Mark a contact as having replied."""
        return self.update_contact(
            phone_number,
            status="replied",
            step=2,
            language=language
        )
    
    def mark_link_sent(self, phone_number: str) -> bool:
        """Mark that the invitation link was sent."""
        return self.update_contact(phone_number, status="link_sent", step=3)
    
    def mark_declined(self, phone_number: str) -> bool:
        """Mark a contact as declined/not interested."""
        return self.update_contact(phone_number, status="declined")
    
    def mark_joined(self, phone_number: str) -> bool:
        """Mark a contact as having joined the community."""
        return self.update_contact(phone_number, status="joined")
    
    def mark_ignored_admin(self, phone_number: str, group_name: str = "", group_id: str = "") -> bool:
        """Mark a contact as an ignored admin."""
        if self.contact_exists(phone_number):
            return self.update_contact(phone_number, status="ignored_admin")
        return self.add_contact(
            phone_number,
            group_name=group_name,
            group_id=group_id,
            status="ignored_admin",
            step=0
        )
    
    def get_daily_contact_count(self, date: Optional[str] = None) -> int:
        """Get count of first contacts made on a specific date."""
        if date is None:
            date = datetime.now().date().isoformat()
        
        records = self._get_all_records()
        count = 0
        for record in records:
            first_contact = record.get("first_contact_date", "")
            if first_contact.startswith(date):
                count += 1
        return count
    
    def get_stats(self) -> Dict:
        """Get database statistics."""
        records = self._get_all_records()
        stats = {status: 0 for status in VALID_STATUSES}
        stats["total"] = len(records)
        
        for record in records:
            status = record.get("status", "")
            if status in stats:
                stats[status] += 1
        
        return stats


# Singleton instance
_db_instance: Optional[SheetsDatabase] = None

def get_database() -> SheetsDatabase:
    """Get or create the database singleton."""
    global _db_instance
    if _db_instance is None:
        credentials_path = os.getenv("GOOGLE_SHEETS_CREDENTIALS_PATH", "credentials.json")
        spreadsheet_name = os.getenv("GOOGLE_SHEETS_SPREADSHEET_NAME", "Ralph_GCE_Prospection_DB")
        _db_instance = SheetsDatabase(credentials_path, spreadsheet_name)
    return _db_instance