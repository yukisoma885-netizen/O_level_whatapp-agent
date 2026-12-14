"""
Conversation memory module for Ralph agent.
Stores conversation history in Google Sheets 'Conversations' tab for context-aware responses.
"""

import os
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
from typing import Optional, Dict, List
import logging
import json

logger = logging.getLogger(__name__)

# Google Sheets scopes
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly"
]

# Conversations tab headers
CONVERSATION_HEADERS = [
    "id",              # Unique conversation ID
    "phone_number",    # Contact phone number
    "direction",       # "in" or "out"
    "message",         # Message content
    "message_type",    # "text", "image", "document", etc.
    "timestamp",       # ISO format timestamp
    "group_id",        # Group ID if group message, empty if private
    "group_name",      # Group name if group message
    "status",          # Message status: "sent", "delivered", "read", "failed"
    "metadata"         # JSON string for additional data
]

# Valid statuses for conversations
CONVERSATION_STATUSES = ["sent", "delivered", "read", "failed"]


class ConversationMemory:
    """Manages conversation history in Google Sheets 'Conversations' tab."""
    
    def __init__(self, credentials_path: str, spreadsheet_name: str = "Ralph_GCE_Prospection_DB"):
        self.credentials_path = credentials_path
        self.spreadsheet_name = spreadsheet_name
        self._client = None
        self._sheet = None
        self._initialize()
    
    def _initialize(self):
        """Initialize Google Sheets client and open/create Conversations worksheet."""
        try:
            creds = Credentials.from_service_account_file(
                self.credentials_path, scopes=SCOPES
            )
            self._client = gspread.authorize(creds)
            
            # Try to open existing spreadsheet
            try:
                spreadsheet = self._client.open(self.spreadsheet_name)
            except gspread.SpreadsheetNotFound:
                spreadsheet = self._client.create(self.spreadsheet_name)
                logger.info(f"Created new spreadsheet: {self.spreadsheet_name}")
            
            # Get or create Conversations worksheet
            try:
                self._sheet = spreadsheet.worksheet("Conversations")
            except gspread.WorksheetNotFound:
                self._sheet = spreadsheet.add_worksheet(
                    title="Conversations", 
                    rows=50000, 
                    cols=len(CONVERSATION_HEADERS)
                )
                logger.info("Created Conversations worksheet")
            
            # Ensure headers exist
            self._ensure_headers()
            
        except Exception as e:
            logger.error(f"Failed to initialize Conversation Memory: {e}")
            raise
    
    def _ensure_headers(self):
        """Ensure the first row has correct headers."""
        try:
            first_row = self._sheet.row_values(1)
            if not first_row or first_row != CONVERSATION_HEADERS:
                self._sheet.update('A1', [CONVERSATION_HEADERS])
                logger.info("Initialized Conversations sheet headers")
        except Exception as e:
            logger.error(f"Failed to ensure headers: {e}")
    
    def add_message(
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
        if direction not in ("in", "out"):
            logger.error(f"Invalid direction: {direction}")
            return False
        
        if status not in CONVERSATION_STATUSES:
            logger.error(f"Invalid status: {status}")
            return False
        
        # Generate unique ID
        conv_id = f"{phone_number}_{datetime.now().timestamp()}"
        
        row = [
            conv_id,
            phone_number,
            direction,
            message,
            message_type,
            datetime.now().isoformat(),
            group_id,
            group_name,
            status,
            json.dumps(metadata) if metadata else ""
        ]
        
        try:
            self._sheet.append_row(row)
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
            records = self._sheet.get_all_records()
            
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
    
    def update_message_status(self, conv_id: str, status: str) -> bool:
        """Update message delivery status."""
        if status not in CONVERSATION_STATUSES:
            return False
        
        try:
            records = self._sheet.get_all_records()
            for i, record in enumerate(records):
                if record.get("id") == conv_id:
                    row_index = i + 2
                    self._sheet.update(f"I{row_index}", [[status]])
                    return True
            return False
        except Exception as e:
            logger.error(f"Failed to update message status: {e}")
            return False
    
    def get_stats(self) -> Dict:
        """Get conversation memory statistics."""
        try:
            records = self._sheet.get_all_records()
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


# Singleton instance
_memory_instance: Optional[ConversationMemory] = None


def get_memory() -> ConversationMemory:
    """Get or create the conversation memory singleton."""
    global _memory_instance
    if _memory_instance is None:
        from config import get_config
        config = get_config()
        _memory_instance = ConversationMemory(
            credentials_path=config.GOOGLE_SHEETS_CREDENTIALS_PATH,
            credentials_json=config.GOOGLE_SHEETS_CREDENTIALS_JSON,
            spreadsheet_name=config.GOOGLE_SHEETS_SPREADSHEET_NAME,
            conversations_tab=config.GOOGLE_SHEETS_CONVERSATIONS_TAB,
            timezone=config.TIMEZONE
        )
    return _memory_instance