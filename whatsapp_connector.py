"""
WhatsApp connector module for Ralph agent.
Interfaces with a WhatsApp gateway (e.g., WhatsApp Web API, Baileys, or similar).
"""

import os
import json
import logging
import asyncio
import random
from typing import Optional, Dict, List, Callable, Any
from dataclasses import dataclass
from enum import Enum
from datetime import datetime

import httpx

logger = logging.getLogger(__name__)


class MessageType(Enum):
    TEXT = "text"
    IMAGE = "image"
    DOCUMENT = "document"
    AUDIO = "audio"


@dataclass
class WhatsAppMessage:
    """Represents a WhatsApp message."""
    id: str
    from_number: str
    to_number: str
    body: str
    type: MessageType
    timestamp: datetime
    group_id: Optional[str] = None
    group_name: Optional[str] = None
    sender_name: Optional[str] = None
    is_from_me: bool = False
    is_group: bool = False
    participant: Optional[str] = None  # For group messages, the actual sender


@dataclass
class GroupParticipant:
    """Represents a group participant."""
    phone_number: str
    name: Optional[str]
    is_admin: bool
    is_super_admin: bool = False


class WhatsAppConnector:
    """
    WhatsApp connector that interfaces with a gateway.
    
    Expected gateway API endpoints (adapt to your gateway):
    - GET /session/status - Check connection status
    - POST /session/start - Start session (QR code)
    - GET /session/qr - Get QR code for pairing
    - POST /messages/send - Send message
    - GET /groups - List groups
    - GET /groups/{id}/participants - Get group participants
    - Webhook: POST /webhook - Receive incoming messages
    """
    
    def __init__(
        self,
        gateway_url: str,
        session_name: str = "ralph_gce",
        api_key: Optional[str] = None
    ):
        self.gateway_url = gateway_url.rstrip("/")
        self.session_name = session_name
        self.api_key = api_key or os.getenv("WHATSAPP_GATEWAY_API_KEY")
        
        self._http_client = httpx.AsyncClient(timeout=30.0)
        self._message_handler: Optional[Callable] = None
        self._connected = False
        self._my_number: Optional[str] = None
    
    @property
    def headers(self) -> Dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h
    
    async def close(self):
        """Close HTTP client."""
        await self._http_client.aclose()
    
    async def check_connection(self) -> bool:
        """Check if WhatsApp session is connected."""
        try:
            response = await self._http_client.get(
                f"{self.gateway_url}/session/status",
                params={"session": self.session_name},
                headers=self.headers
            )
            if response.status_code == 200:
                data = response.json()
                self._connected = data.get("connected", False)
                self._my_number = data.get("me", {}).get("id", "").replace("@c.us", "")
                return self._connected
            return False
        except Exception as e:
            logger.error(f"Connection check failed: {e}")
            return False
    
    async def start_session(self) -> Optional[str]:
        """Start WhatsApp session and return QR code if needed."""
        try:
            response = await self._http_client.post(
                f"{self.gateway_url}/session/start",
                json={"session": self.session_name},
                headers=self.headers
            )
            if response.status_code == 200:
                data = response.json()
                return data.get("qr")
            return None
        except Exception as e:
            logger.error(f"Session start failed: {e}")
            return None
    
    async def get_qr_code(self) -> Optional[str]:
        """Get current QR code for pairing."""
        try:
            response = await self._http_client.get(
                f"{self.gateway_url}/session/qr",
                params={"session": self.session_name},
                headers=self.headers
            )
            if response.status_code == 200:
                data = response.json()
                return data.get("qr")
            return None
        except Exception as e:
            logger.error(f"Get QR failed: {e}")
            return None
    
    async def send_message(
        self,
        to: str,
        message: str,
        message_type: MessageType = MessageType.TEXT
    ) -> bool:
        """Send a message to a contact or group."""
        try:
            # Add human-like delay before sending
            await self._human_delay()
            
            payload = {
                "session": self.session_name,
                "to": to,
                "message": message,
                "type": message_type.value
            }
            
            response = await self._http_client.post(
                f"{self.gateway_url}/messages/send",
                json=payload,
                headers=self.headers
            )
            
            if response.status_code == 200:
                logger.info(f"Message sent to {to}")
                return True
            else:
                logger.error(f"Send failed {response.status_code}: {response.text}")
                return False
                
        except Exception as e:
            logger.error(f"Send message error: {e}")
            return False
    
    async def send_typing_indicator(self, to: str, duration: float = 2.0):
        """Send typing indicator (if gateway supports it)."""
        try:
            await self._http_client.post(
                f"{self.gateway_url}/chat/typing",
                json={"session": self.session_name, "to": to, "duration": duration},
                headers=self.headers
            )
        except Exception:
            pass  # Typing indicator is optional
    
    async def get_groups(self) -> List[Dict]:
        """Get list of groups the bot is in."""
        try:
            response = await self._http_client.get(
                f"{self.gateway_url}/groups",
                params={"session": self.session_name},
                headers=self.headers
            )
            if response.status_code == 200:
                return response.json().get("groups", [])
            return []
        except Exception as e:
            logger.error(f"Get groups failed: {e}")
            return []
    
    async def get_group_participants(self, group_id: str) -> List[GroupParticipant]:
        """Get participants of a group with admin status."""
        try:
            response = await self._http_client.get(
                f"{self.gateway_url}/groups/{group_id}/participants",
                params={"session": self.session_name},
                headers=self.headers
            )
            if response.status_code == 200:
                data = response.json()
                participants = []
                for p in data.get("participants", []):
                    participants.append(GroupParticipant(
                        phone_number=p.get("id", "").replace("@c.us", ""),
                        name=p.get("name") or p.get("pushname"),
                        is_admin=p.get("isAdmin", False),
                        is_super_admin=p.get("isSuperAdmin", False)
                    ))
                return participants
            return []
        except Exception as e:
            logger.error(f"Get participants failed: {e}")
            return []
    
    async def get_group_info(self, group_id: str) -> Optional[Dict]:
        """Get group information."""
        try:
            response = await self._http_client.get(
                f"{self.gateway_url}/groups/{group_id}",
                params={"session": self.session_name},
                headers=self.headers
            )
            if response.status_code == 200:
                return response.json()
            return None
        except Exception as e:
            logger.error(f"Get group info failed: {e}")
            return None
    
    def set_message_handler(self, handler: Callable[[WhatsAppMessage], Any]):
        """Set the callback for incoming messages."""
        self._message_handler = handler
    
    async def handle_webhook(self, payload: Dict) -> Dict:
        """Process incoming webhook from gateway."""
        try:
            # Parse message from webhook payload (format depends on gateway)
            message = self._parse_webhook_message(payload)
            if message and self._message_handler:
                await self._message_handler(message)
            return {"status": "ok"}
        except Exception as e:
            logger.error(f"Webhook handling error: {e}")
            return {"status": "error", "message": str(e)}
    
    def _parse_webhook_message(self, payload: Dict) -> Optional[WhatsAppMessage]:
        """Parse webhook payload into WhatsAppMessage (adapt to your gateway format)."""
        try:
            # Common format - adapt based on your gateway
            msg_data = payload.get("message") or payload.get("data", {}).get("message") or payload
            
            from_number = msg_data.get("from", "").replace("@c.us", "")
            to_number = msg_data.get("to", "").replace("@c.us", "")
            body = msg_data.get("body") or msg_data.get("text", "")
            msg_type = MessageType(msg_data.get("type", "text"))
            timestamp_str = msg_data.get("timestamp") or msg_data.get("time")
            
            if timestamp_str:
                timestamp = datetime.fromtimestamp(int(timestamp_str))
            else:
                timestamp = datetime.now()
            
            group_id = msg_data.get("groupId") or msg_data.get("chat", {}).get("id")
            is_group = bool(group_id and "@g.us" in str(group_id))
            if group_id:
                group_id = group_id.replace("@g.us", "")
            
            return WhatsAppMessage(
                id=msg_data.get("id", ""),
                from_number=from_number,
                to_number=to_number,
                body=body,
                type=msg_type,
                timestamp=timestamp,
                group_id=group_id,
                group_name=msg_data.get("groupName") or msg_data.get("chat", {}).get("name"),
                sender_name=msg_data.get("pushname") or msg_data.get("sender", {}).get("name"),
                is_from_me=msg_data.get("fromMe", False),
                is_group=is_group,
                participant=msg_data.get("participant", "").replace("@c.us", "") if msg_data.get("participant") else None
            )
        except Exception as e:
            logger.error(f"Parse webhook error: {e}")
            return None
    
    async def _human_delay(self, min_seconds: float = 2.0, max_seconds: float = 5.0):
        """Add human-like delay before sending."""
        delay = random.uniform(min_seconds, max_seconds)
        await asyncio.sleep(delay)
    
    async def prospecting_delay(self, min_seconds: float = 45.0, max_seconds: float = 120.0):
        """Longer delay between prospecting contacts."""
        delay = random.uniform(min_seconds, max_seconds)
        logger.info(f"Prospecting delay: {delay:.1f}s")
        await asyncio.sleep(delay)


# Singleton instance
_whatsapp_connector: Optional[WhatsAppConnector] = None

def get_whatsapp_connector() -> WhatsAppConnector:
    """Get or create the WhatsApp connector singleton."""
    global _whatsapp_connector
    if _whatsapp_connector is None:
        gateway_url = os.getenv("WHATSAPP_GATEWAY_URL", "http://localhost:3000")
        session_name = os.getenv("WHATSAPP_SESSION_NAME", "ralph_gce")
        api_key = os.getenv("WHATSAPP_GATEWAY_API_KEY")
        _whatsapp_connector = WhatsAppConnector(gateway_url, session_name, api_key)
    return _whatsapp_connector