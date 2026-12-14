"""
Google Sheets database module for Ralph's anti-duplicate memory.
Uses gspread with service account authentication.
Includes Prospection tracking and Conversation history tabs.
"""

import os
import json
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
from typing import Optional, Dict, List
import logging

try:
    import zoneinfo
    ZONEINFO_AVAILABLE = True
except ImportError:
    ZONEINFO_AVAILABLE = False

logger = logging.getLogger(__name__)

# Google Sheets scopes
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly"
]

# Default timezone
DEFAULT_TIMEZONE = "Africa/Douala"

# Prospection tab headers
PROSPECTION_HEADERS = [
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

# Conversations tab headers
CONVERSATION_HEADERS = [
    "id",
    "phone_number",
    "direction",
    "message",
    "message_type",
    "timestamp",
    "group_id",
    "group_name",
    "status",
    "metadata"
]

# Default tab names
DEFAULT_PROSPECTION_TAB = "Prospection"
DEFAULT_CONVERSATIONS_TAB = "Conversations"

# Valid statuses for prospection
VALID_STATUSES = [
    "ignored_admin",
    "contacted_step1",
    "replied",
    "link_sent",
    "declined",
    "joined"
]

# Valid statuses for conversations
CONVERSATION_STATUSES = ["sent", "delivered", "read", "failed"]


class SheetsDatabase:
    """Manages the Google Sheets database for prospection tracking and conversation history."""
    
    def __init__(
        self,
        credentials_path: str = "credentials.json",
        credentials_json: Optional[str] = None,
        spreadsheet_name: str = "Ralph_GCE_Prospection_DB",
        prospection_tab: str = DEFAULT_PROSPECTION_TAB,
        conversations_tab: str = DEFAULT_CONVERSATIONS_TAB,
        timezone: str = DEFAULT_TIMEZONE
    ):
        self.credentials_path = credentials_path
        self.credentials_json = credentials_json
        self.spreadsheet_name = spreadsheet_name
        self.prospection_tab = prospection_tab
        self.conversations_tab = conversations_tab
        self.timezone = timezone
        self._client = None
        self._prospection_sheet = None
        self._conversations_sheet = None
        self._initialized = False
        self._initialize()
    
    def _get_timezone(self):
        """Get timezone object for the configured timezone."""
        if ZONEINFO_AVAILABLE:
            try:
                return zoneinfo.ZoneInfo(self.timezone)
            except Exception:
                pass
        # Fallback to UTC if zoneinfo not available or timezone invalid
        if ZONEINFO_AVAILABLE:
            return zoneinfo.ZoneInfo("UTC")
        return None
    
    def _now_local(self) -> datetime:
        """Get current datetime in the configured timezone."""
        tz = self._get_timezone()
        if tz:
            return datetime.now(tz)
        return datetime.utcnow()
    
    def _initialize(self):
        """Initialize Google Sheets client and open/create spreadsheet with both tabs."""
        try:
            # Load credentials from JSON string or file
            if self.credentials_json:
                try:
                    creds_info = json.loads(self.credentials_json)
                    creds = Credentials.from_service_account_info(creds_info, scopes=SCOPES)
                except json.JSONDecodeError as e:
                    logger.error(f"Invalid GOOGLE_SHEETS_CREDENTIALS_JSON: {e}")
                    raise
            else:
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
            
            # Get or create Prospection worksheet
            try:
                self._prospection_sheet = spreadsheet.worksheet(self.prospection_tab)
            except gspread.WorksheetNotFound:
                self._prospection_sheet = spreadsheet.add_worksheet(
                    title=self.prospection_tab, 
                    rows=10000, 
                    cols=len(PROSPECTION_HEADERS)
                )
                logger.info(f"Created {self.prospection_tab} worksheet")
            
            # Get or create Conversations worksheet
            try:
                self._conversations_sheet = spreadsheet.worksheet(self.conversations_tab)
            except gspread.WorksheetNotFound:
                self._conversations_sheet = spreadsheet.add_worksheet(
                    title=self.conversations_tab, 
                    rows=50000, 
                    cols=len(CONVERSATION_HEADERS)
                )
                logger.info(f"Created {self.conversations_tab} worksheet")
            
            # Ensure headers exist for both tabs
            self._ensure_prospection_headers()
            self._ensure_conversation_headers()
            
            self._initialized = True
            
        except Exception as e:
            logger.error(f"Failed to initialize Google Sheets: {e}")
            # Don't raise - allow graceful degradation
            self._initialized = False
    
    def is_initialized(self) -> bool:
        """Check if database was successfully initialized."""
        return self._initialized
    
    def _ensure_prospection_headers(self):
        """Ensure the Prospection tab has correct headers."""
        if not self._initialized or not self._prospection_sheet:
            return
        try:
            first_row = self._prospection_sheet.row_values(1)
            if not first_row or first_row != PROSPECTION_HEADERS:
                self._prospection_sheet.update('A1', [PROSPECTION_HEADERS])
                logger.info("Initialized Prospection sheet headers")
        except Exception as e:
            logger.error(f"Failed to ensure Prospection headers: {e}")
    
    def _ensure_conversation_headers(self):
        """Ensure the Conversations tab has correct headers."""
        if not self._initialized or not self._conversations_sheet:
            return
        try:
            first_row = self._conversations_sheet.row_values(1)
            if not first_row or first_row != CONVERSATION_HEADERS:
                self._conversations_sheet.update('A1', [CONVERSATION_HEADERS])
                logger.info("Initialized Conversations sheet headers")
        except Exception as e:
            logger.error(f"Failed to ensure Conversations headers: {e}")
    
    # ==================== PROSPECTION METHODS ====================
    
    def _get_prospection_records(self) -> List[Dict]:
        """Get all records from the Prospection sheet."""
        try:
            return self._prospection_sheet.get_all_records()
        except Exception as e:
            logger.error(f"Failed to get prospection records: {e}")
            return []
    
    def contact_exists(self, phone_number: str) -> bool:
        """Check if a contact already exists in the database."""
        records = self._get_prospection_records()
        for record in records:
            if record.get("phone_number") == phone_number:
                return True
        return False
    
    def get_contact(self, phone_number: str) -> Optional[Dict]:
        """Get a contact's full record by phone number."""
        records = self._get_prospection_records()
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
        if not self._initialized:
            logger.error("Database not initialized")
            return False
        
        if self.contact_exists(phone_number):
            logger.warning(f"Contact {phone_number} already exists")
            return False
        
        if status not in VALID_STATUSES:
            logger.error(f"Invalid status: {status}")
            return False
        
        now = self._now_local().isoformat()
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
            self._prospection_sheet.append_row(row)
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
        if not self._initialized:
            logger.error("Database not initialized")
            return False
        
        records = self._get_prospection_records()
        row_index = None
        
        for i, record in enumerate(records):
            if record.get("phone_number") == phone_number:
                row_index = i + 2  # +2 because 1-based index and header row
                break
        
        if row_index is None:
            logger.warning(f"Contact {phone_number} not found for update")
            return False
        
        updates = []
        now = self._now_local().isoformat()
        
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
            self._prospection_sheet.batch_update(updates)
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
        """Get count of first contacts made on a specific date (in local timezone)."""
        if not self._initialized:
            return 0
        
        if date is None:
            date = self._now_local().date().isoformat()
        
        records = self._get_prospection_records()
        count = 0
        for record in records:
            first_contact = record.get("first_contact_date", "")
            if first_contact.startswith(date):
                count += 1
        return count
    
    def get_prospection_stats(self) -> Dict:
        """Get prospection database statistics."""
        records = self._get_prospection_records()
        stats = {status: 0 for status in VALID_STATUSES}
        stats["total"] = len(records)
        
        for record in records:
            status = record.get("status", "")
            if status in stats:
                stats[status] += 1
        
        return stats
    
    # ==================== CONVERSATION METHODS ====================
    
    def add_conversation_message(
        self,
        phone_number: str,
        direction: str,
        message: str,
        message_type: str = "text",
        group_id: str = "",
        group_name: str = "",
        status: str = "sent",
        metadata: Optional[Dict] = None
    ) -> bool:
        """Add a message to conversation history."""
        if not self._initialized:
            logger.error("Database not initialized")
            return False
        
        if direction not in ("in", "out"):
            logger.error(f"Invalid direction: {direction}")
            return False
        
        if status not in CONVERSATION_STATUSES:
            logger.error(f"Invalid status: {status}")
            return False
        
        # Generate unique ID
        conv_id = f"{phone_number}_{self._now_local().timestamp()}"
        
        row = [
            conv_id,
            phone_number,
            direction,
            message,
            message_type,
            self._now_local().isoformat(),
            group_id,
            group_name,
            status,
            json.dumps(metadata) if metadata else ""
        ]
        
        try:
            self._conversations_sheet.append_row(row)
            return True
        except Exception as e:
            logger.error(f"Failed to add message to conversation history: {e}")
            return False
    
    def get_conversation_history(
        self,
        phone_number: str,
        limit: int = 20,
        group_id: Optional[str] = None
    ) -> List[Dict]:
        """Get recent conversation history for a contact."""
        try:
            records = self._conversations_sheet.get_all_records()
            
            # Filter by phone number and optionally group
            filtered = []
            for record in records:
                if record.get("phone_number") == phone_number:
                    if group_id is None or record.get("group_id") == group_id:
                        filtered.append(record)
            
            # Sort by timestamp (newest first) and limit
            filtered.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
            return filtered[:limit]
            
        except Exception as e:
            logger.error(f"Failed to get conversation history: {e}")
            return []
    
    def get_conversation_context(
        self,
        phone_number: str,
        max_messages: int = 10,
        group_id: Optional[str] = None
    ) -> List[Dict[str, str]]:
        """Get formatted conversation context for LLM (role/content format)."""
        history = self.get_conversation_history(phone_number, max_messages * 2, group_id)
        
        # Reverse to get chronological order
        history.reverse()
        
        context = []
        for record in history[-max_messages:]:
            role = "user" if record.get("direction") == "in" else "assistant"
            content = record.get("message", "")
            if content:
                context.append({"role": role, "content": content})
        
        return context
    
    def update_conversation_status(self, conv_id: str, status: str) -> bool:
        """Update message delivery status."""
        if status not in CONVERSATION_STATUSES:
            return False
        
        try:
            records = self._conversations_sheet.get_all_records()
            for i, record in enumerate(records):
                if record.get("id") == conv_id:
                    row_index = i + 2
                    self._conversations_sheet.update(f"I{row_index}", [[status]])
                    return True
            return False
        except Exception as e:
            logger.error(f"Failed to update conversation status: {e}")
            return False
    
    def get_conversation_stats(self) -> Dict:
        """Get conversation memory statistics."""
        try:
            records = self._conversations_sheet.get_all_records()
            stats = {
                "total_messages": len(records),
                "incoming": 0,
                "outgoing": 0,
                "unique_contacts": set(),
                "groups": set()
            }
            
            for record in records:
                if record.get("direction") == "in":
                    stats["incoming"] += 1
                else:
                    stats["outgoing"] += 1
                
                phone = record.get("phone_number")
                if phone:
                    stats["unique_contacts"].add(phone)
                
                group = record.get("group_id")
                if group:
                    stats["groups"].add(group)
            
            stats["unique_contacts"] = len(stats["unique_contacts"])
            stats["groups"] = len(stats["groups"])
            
            return stats
        except Exception as e:
            logger.error(f"Failed to get conversation stats: {e}")
            return {}
    
    def get_stats(self) -> Dict:
        """Get combined database statistics."""
        prospection_stats = self.get_prospection_stats()
        conversation_stats = self.get_conversation_stats()
        
        return {
            "prospection": prospection_stats,
            "conversations": conversation_stats
        }


# Singleton instance
_db_instance: Optional[SheetsDatabase] = None

def get_database() -> SheetsDatabase:
    """Get or create the database singleton."""
    global _db_instance
    if _db_instance is None:
        from config import get_config
        config = get_config()
        _db_instance = SheetsDatabase(
            credentials_path=config.GOOGLE_SHEETS_CREDENTIALS_PATH,
            credentials_json=config.GOOGLE_SHEETS_CREDENTIALS_JSON,
            spreadsheet_name=config.GOOGLE_SHEETS_SPREADSHEET_NAME,
            prospection_tab=config.GOOGLE_SHEETS_PROSPECTION_TAB,
            conversations_tab=config.GOOGLE_SHEETS_CONVERSATIONS_TAB,
            timezone=config.TIMEZONE
        )
    return _db_instance