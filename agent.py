"""
Main agent logic for Ralph - handles prospection and community animation.
"""

import os
import re
import random
import logging
import asyncio
from typing import Optional, List, Dict, Set
from datetime import datetime
from dataclasses import dataclass

from config import get_config
from prompts import (
    SYSTEM_PROMPT,
    PROSPECTION_STEP1_VARIATIONS,
    PROSPECTION_STEP2_TEMPLATE,
    COMMUNITY_WELCOME,
    COMMUNITY_REVISION_QUESTIONS,
    PAMPHLET_TRIGGERS,
    PAMPHLET_RESPONSE,
    FALLBACK_RESPONSES,
    ADMIN_KEYWORDS
)
from database import get_database, SheetsDatabase
from memory import get_memory, ConversationMemory
from llm_client import get_llm_client, LLMClient
from whatsapp_connector import get_whatsapp_connector, WhatsAppConnector, WhatsAppMessage, GroupParticipant

logger = logging.getLogger(__name__)


@dataclass
class ProspectionTarget:
    """Represents a target for prospection."""
    phone_number: str
    name: Optional[str]
    group_id: str
    group_name: str
    is_admin: bool


class RalphAgent:
    """Main agent class orchestrating prospection and community animation."""
    
    def __init__(self):
        self.config = get_config()
        self.db: SheetsDatabase = get_database()
        self.memory: ConversationMemory = get_memory()
        self.llm: LLMClient = get_llm_client()
        self.whatsapp: WhatsAppConnector = get_whatsapp_connector()
        
        # Community group ID (where animation happens)
        self.community_group_id = self.config.COMMUNITY_GROUP_ID
        self.invite_link = self.config.COMMUNITY_INVITE_LINK
        
        # Prospection settings
        self.max_daily_contacts = self.config.MAX_DAILY_CONTACTS
        self.prospection_groups = self.config.PROSPECTION_GROUP_IDS
        
        # State
        self._running = False
        self._processed_today = 0
    
    async def start(self):
        """Start the agent."""
        logger.info("Starting Ralph agent...")
        
        # Check WhatsApp connection
        connected = await self.whatsapp.check_connection()
        if not connected:
            logger.warning("WhatsApp not connected. Attempting to start session...")
            qr = await self.whatsapp.start_session()
            if qr:
                logger.info(f"QR Code generated. Scan with WhatsApp: {qr[:50]}...")
            else:
                logger.error("Failed to start WhatsApp session")
                return False
        
        # Set message handler
        self.whatsapp.set_message_handler(self.handle_incoming_message)
        
        self._running = True
        logger.info("Ralph agent started successfully")
        return True
    
    async def stop(self):
        """Stop the agent."""
        self._running = False
        await self.llm.close()
        await self.whatsapp.close()
        logger.info("Ralph agent stopped")
    
    # ==================== MESSAGE HANDLING ====================
    
    async def handle_incoming_message(self, message: WhatsAppMessage):
        """Route incoming messages to appropriate handler."""
        if message.is_from_me:
            return
        
        logger.info(f"Received message from {message.from_number}: {message.body[:50]}")
        
        # Store incoming message in conversation memory
        self.memory.add_conversation_message(
            phone_number=message.from_number,
            direction="in",
            message=message.body,
            message_type=message.message_type,
            group_id=message.group_id or "",
            group_name="",  # Could be enhanced with group name lookup
            status="delivered"
        )
        
        if message.is_group:
            await self.handle_group_message(message)
        else:
            await self.handle_private_message(message)
    
    async def handle_private_message(self, message: WhatsAppMessage):
        """Handle private messages (replies to prospection)."""
        phone = message.from_number
        
        # Check if this is a reply to our prospection
        contact = self.db.get_contact(phone)
        if not contact:
            # Not a prospection contact, maybe general inquiry
            await self.handle_general_inquiry(message)
            return
        
        status = contact.get("status")
        
        if status == "contacted_step1":
            # This is a reply to step 1
            await self.handle_step1_reply(message, contact)
        elif status == "replied":
            # Already replied, maybe asking for link or more info
            await self.handle_follow_up(message, contact)
        else:
            # Other statuses - just acknowledge
            await self.send_fallback_reply(message)
    
    async def handle_step1_reply(self, message: WhatsAppMessage, contact: Dict):
        """Handle reply to initial prospection message."""
        phone = message.from_number
        body = message.body.lower().strip()
        
        # Detect language
        language = self.detect_language(message.body)
        
        # Check if positive/interest response
        positive_keywords = [
            "oui", "yes", "yeah", "yep", "sure", "ok", "d'accord", "intéressé",
            "interesse", "intéressée", "intéressé", "pourquoi pas", "c'est quoi",
            "c'est quoi ?", "quel groupe", "quel lien", "le lien", "link",
            "group", "groupe", "communauté", "communaute", "aide", "revision",
            "révision", "annales", "sujets", "corrigés", "corrige"
        ]
        
        negative_keywords = [
            "non", "no", "nope", "pas intéressé", "pas interesse", "pas envie",
            "déjà", "deja", "fini", "terminé", "termine", "pas candidat",
            "pas cette année", "pas cette annee", "laisse", "laisse tomber",
            "arrête", "arrete", "stop", "spam", "robot", "bot", "ia"
        ]
        
        is_positive = any(kw in body for kw in positive_keywords)
        is_negative = any(kw in body for kw in negative_keywords)
        
        if is_negative and not is_positive:
            # Declined
            self.db.mark_declined(phone)
            await self._send_and_log(phone, "Compris, bon courage pour la suite ! 👍")
            return
        
        if is_positive or len(body) > 3:  # Any meaningful reply
            # Mark as replied
            self.db.mark_as_replied(phone, language)
            
            # Send step 2 with invite link
            step2_msg = PROSPECTION_STEP2_TEMPLATE.format(invite_link=self.invite_link)
            await self._send_and_log(phone, step2_msg)
            
            # Update status to link_sent
            self.db.mark_link_sent(phone)
        else:
            # Unclear reply, mark as replied but don't send link yet
            self.db.mark_as_replied(phone, language)
            await self.send_fallback_reply(message)
    
    async def handle_follow_up(self, message: WhatsAppMessage, contact: Dict):
        """Handle follow-up messages after link sent."""
        phone = message.from_number
        body = message.body.lower()
        
        # Check if asking about pamphlets
        if any(trigger in body for trigger in PAMPHLET_TRIGGERS):
            await self._send_and_log(phone, PAMPHLET_RESPONSE)
            return
        
        # Check if joined confirmation
        joined_keywords = ["rejoint", "rejoins", "dans le groupe", "dans le group", "merci", "ok", "c'est bon"]
        if any(kw in body for kw in joined_keywords):
            self.db.mark_joined(phone)
            await self._send_and_log(phone, "Super ! Bienvenue dans la communauté 🎓💪")
            return
        
        # General fallback
        await self.send_fallback_reply(message)
    
    async def handle_group_message(self, message: WhatsAppMessage):
        """Handle messages in groups (community animation)."""
        # Only animate in the community group
        if message.group_id != self.community_group_id:
            return
        
        body = message.body.lower()
        
        # Welcome new members (if we can detect join messages)
        # This depends on gateway - some send system messages for joins
        
        # Check for pamphlet triggers
        if any(trigger in body for trigger in PAMPHLET_TRIGGERS):
            await self._send_and_log(message.group_id, PAMPHLET_RESPONSE, group_id=message.group_id)
            return
        
        # Check for revision/help requests
        help_keywords = ["aide", "help", "comprends pas", "comprend pas", "explique", "comment faire", "bloqué", "bloque"]
        if any(kw in body for kw in help_keywords):
            # Use LLM to give helpful response
            await self.llm_assist_in_group(message)
            return
        
        # Occasionally send revision questions (low frequency)
        if random.random() < 0.02:  # 2% chance
            await self.send_revision_question(message.group_id)
    
    async def handle_general_inquiry(self, message: WhatsAppMessage):
        """Handle general private messages not from prospection."""
        phone = message.from_number
        body = message.body.lower()
        
        # Check for pamphlet interest
        if any(trigger in body for trigger in PAMPHLET_TRIGGERS):
            await self._send_and_log(phone, PAMPHLET_RESPONSE)
            return
        
        # Check for community link request
        link_keywords = ["groupe", "group", "communauté", "communaute", "lien", "link", "invitation", "rejoindre"]
        if any(kw in body for kw in link_keywords):
            await self._send_and_log(
                phone,
                f"Voici le lien du groupe d'entraide GCE : {self.invite_link}\nBienvenue ! 🎓"
            )
            return
        
        # Use LLM for general conversation
        await self.llm_chat_private(message)
    
    async def _send_and_log(self, to: str, message: str, group_id: str = "", group_name: str = "") -> bool:
        """Send a message and log it to conversation memory."""
        success = await self.whatsapp.send_message(to, message)
        if success:
            self.memory.add_conversation_message(
                phone_number=to,
                direction="out",
                message=message,
                message_type="text",
                group_id=group_id,
                group_name=group_name,
                status="sent"
            )
        return success
    
    async def send_fallback_reply(self, message: WhatsAppMessage):
        """Send a polite fallback reply."""
        reply = random.choice(FALLBACK_RESPONSES)
        await self._send_and_log(message.from_number, reply)
    
    async def llm_assist_in_group(self, message: WhatsAppMessage):
        """Use LLM to assist in group."""
        try:
            # Get conversation history for context
            history = self.memory.get_conversation_context(message.from_number, max_messages=6)
            
            response = await self.llm.generate(
                system_prompt=SYSTEM_PROMPT + "\n\nTu es dans un groupe d'entraide GCE. Réponds brièvement (1-2 phrases) pour aider l'élève.",
                user_message=message.body,
                temperature=0.7,
                max_tokens=200,
                conversation_history=history
            )
            if response.success:
                await self.whatsapp.send_message(message.group_id, response.content)
        except Exception as e:
            logger.error(f"LLM group assist error: {e}")
    
    async def llm_chat_private(self, message: WhatsAppMessage):
        """Use LLM for private chat."""
        try:
            # Get conversation history for context
            history = self.memory.get_conversation_context(message.from_number, max_messages=10)
            
            response = await self.llm.generate(
                system_prompt=SYSTEM_PROMPT,
                user_message=message.body,
                temperature=0.7,
                max_tokens=300,
                conversation_history=history
            )
            if response.success:
                await self.whatsapp.send_message(message.from_number, response.content)
        except Exception as e:
            logger.error(f"LLM private chat error: {e}")
    
    async def send_revision_question(self, group_id: str):
        """Send a random revision question to the group."""
        question = random.choice(COMMUNITY_REVISION_QUESTIONS)
        await self.whatsapp.send_message(group_id, question)
    
    # ==================== PROSPECTION ====================
    
    async def run_prospection_cycle(self):
        """Run one cycle of prospection across configured groups."""
        if not self._running:
            return
        
        # Check daily limit
        daily_count = self.db.get_daily_contact_count()
        if daily_count >= self.max_daily_contacts:
            logger.info(f"Daily contact limit reached ({daily_count}/{self.max_daily_contacts})")
            return
        
        remaining = self.max_daily_contacts - daily_count
        logger.info(f"Starting prospection cycle. Daily: {daily_count}/{self.max_daily_contacts}, remaining: {remaining}")
        
        for group_id in self.prospection_groups:
            if not self._running:
                break
            
            if daily_count >= self.max_daily_contacts:
                break
            
            await self.prospect_group(group_id, remaining)
            daily_count = self.db.get_daily_contact_count()
            
            # Delay between groups
            if self._running:
                await asyncio.sleep(random.uniform(30, 60))
    
    async def prospect_group(self, group_id: str, max_contacts: int):
        """Prospect members of a specific group."""
        logger.info(f"Prospecting group: {group_id}")
        
        # Get group participants
        participants = await self.whatsapp.get_group_participants(group_id)
        if not participants:
            logger.warning(f"No participants found for group {group_id}")
            return
        
        # Get group info for name
        group_info = await self.whatsapp.get_group_info(group_id)
        group_name = group_info.get("name", group_id) if group_info else group_id
        
        contacted = 0
        
        for participant in participants:
            if not self._running or contacted >= max_contacts:
                break
            
            # Skip admins
            if participant.is_admin or participant.is_super_admin:
                logger.info(f"Skipping admin: {participant.phone_number}")
                self.db.mark_ignored_admin(
                    participant.phone_number,
                    group_name=group_name,
                    group_id=group_id
                )
                continue
            
            # Skip if already in database
            if self.db.contact_exists(participant.phone_number):
                logger.debug(f"Already in DB: {participant.phone_number}")
                continue
            
            # Skip if it's our own number
            if participant.phone_number == self.whatsapp._my_number:
                continue
            
            # Send step 1 message
            success = await self.send_prospection_step1(
                participant.phone_number,
                participant.name,
                group_id,
                group_name
            )
            
            if success:
                contacted += 1
                # Human-like delay between contacts
                await self.whatsapp.prospecting_delay()
    
    async def send_prospection_step1(
        self,
        phone: str,
        name: Optional[str],
        group_id: str,
        group_name: str
    ) -> bool:
        """Send initial prospection message (step 1)."""
        # Pick a random variation
        message = random.choice(PROSPECTION_STEP1_VARIATIONS)
        
        # Add name if available (occasionally)
        if name and random.random() < 0.3:
            message = f"Salut {name} ! " + message[6:]  # Replace "Salut ! "
        
        success = await self.whatsapp.send_message(phone, message)
        
        if success:
            # Record in database
            self.db.add_contact(
                phone_number=phone,
                name=name or "",
                group_name=group_name,
                group_id=group_id,
                status="contacted_step1",
                step=1,
                language="fr"  # Default, will update on reply
            )
            logger.info(f"Sent step 1 to {phone} (from group {group_name})")
        
        return success
    
    # ==================== COMMUNITY ANIMATION ====================
    
    async def welcome_new_member(self, phone: str, name: Optional[str], group_id: str):
        """Welcome a new member to the community group."""
        if group_id != self.community_group_id:
            return
        
        welcome_msg = COMMUNITY_WELCOME
        if name:
            welcome_msg = f"Bienvenue {name} ! 🎓 " + welcome_msg[10:]
        
        await self.whatsapp.send_message(group_id, welcome_msg)
        
        # Update DB if tracked
        if self.db.contact_exists(phone):
            self.db.mark_joined(phone)
    
    async def periodic_animation(self):
        """Run periodic community animation tasks."""
        if not self.community_group_id:
            return
        
        # Send a revision question occasionally
        if random.random() < 0.1:  # 10% chance each run
            await self.send_revision_question(self.community_group_id)
        
        # Send encouragement message
        if random.random() < 0.05:  # 5% chance
            encouragements = [
                "Courage à tous pour les révisions ! 💪 Le GCE approche mais vous êtes prêts.",
                "Petit rappel : la régularité bat l'intensité. 30min par jour > 5h le week-end 📚",
                "Besoin d'annales ou corrigés ? Les pamphlets GCE sont dispo, dites-moi vos matières 😉",
            ]
            await self.whatsapp.send_message(self.community_group_id, random.choice(encouragements))
    
    # ==================== UTILITIES ====================
    
    def detect_language(self, text: str) -> str:
        """Simple language detection."""
        # Count French vs English common words
        french_words = {"le", "la", "les", "un", "une", "des", "et", "ou", "mais", "donc", "car", "ni", "or", "je", "tu", "il", "elle", "nous", "vous", "ils", "elles", "ce", "cet", "cette", "ces", "mon", "ton", "son", "notre", "votre", "leur", "est", "sont", "ai", "as", "a", "avons", "avez", "ont", "suis", "es", "est", "sommes", "êtes", "sont"}
        english_words = {"the", "a", "an", "and", "or", "but", "so", "for", "nor", "yet", "i", "you", "he", "she", "it", "we", "they", "this", "that", "these", "those", "my", "your", "his", "her", "our", "their", "is", "are", "am", "have", "has", "had", "do", "does", "did", "will", "would", "can", "could", "should", "what", "when", "where", "who", "why", "how"}
        
        words = set(re.findall(r'\b\w+\b', text.lower()))
        fr_count = len(words & french_words)
        en_count = len(words & english_words)
        
        return "fr" if fr_count >= en_count else "en"
    
    def get_stats(self) -> Dict:
        """Get agent statistics."""
        db_stats = self.db.get_stats()
        return {
            "database": db_stats,
            "daily_contacts": self.db.get_daily_contact_count(),
            "max_daily": self.max_daily_contacts,
            "running": self._running,
            "whatsapp_connected": self.whatsapp._connected
        }


# Singleton instance
_agent_instance: Optional[RalphAgent] = None

def get_agent() -> RalphAgent:
    """Get or create the agent singleton."""
    global _agent_instance
    if _agent_instance is None:
        _agent_instance = RalphAgent()
    return _agent_instance