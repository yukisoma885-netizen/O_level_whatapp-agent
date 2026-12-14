"""Configuration module for Ralph GCE Agent."""

import os
import logging
from typing import List, Optional
from functools import lru_cache
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # App
    APP_NAME: str = "Ralph GCE Agent"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    
    # WhatsApp Gateway
    WHATSAPP_GATEWAY_URL: str = "http://localhost:3000"
    WHATSAPP_SESSION_NAME: str = "ralph_gce"
    WHATSAPP_GATEWAY_API_KEY: Optional[str] = None
    
    # Google Sheets
    GOOGLE_SHEETS_CREDENTIALS_PATH: str = "credentials.json"
    GOOGLE_SHEETS_CREDENTIALS_JSON: Optional[str] = None
    GOOGLE_SHEETS_SPREADSHEET_NAME: str = "Ralph_GCE_Prospection_DB"
    GOOGLE_SHEETS_PROSPECTION_TAB: str = "Prospection"
    GOOGLE_SHEETS_CONVERSATIONS_TAB: str = "Conversations"
    
    # LLM Providers
    OPENROUTER_API_KEY: Optional[str] = None
    NEMOTRON_MODEL: str = "nvidia/nemotron-3-ultra-550b-a55b"
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-3.5-flash"
    
    # Community
    COMMUNITY_GROUP_ID: str = ""
    COMMUNITY_INVITE_LINK: str = ""
    
    # Prospection
    PROSPECTION_GROUP_IDS: List[str] = Field(default_factory=list)
    MAX_DAILY_CONTACTS: int = 50
    PROSPECTION_INTERVAL_MINUTES: int = 60
    
    # Animation
    ANIMATION_INTERVAL_MINUTES: int = 120
    
    # Timezone and active hours
    TIMEZONE: str = "Africa/Douala"
    ACTIVE_HOURS: str = "16:00-23:59,04:00-06:00"
    
    # Security
    JOB_SECRET_TOKEN: Optional[str] = None
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = True
        extra = "ignore"


@lru_cache()
def get_config() -> Settings:
    """Get cached settings instance."""
    return Settings()


def setup_logging():
    """Configure application logging."""
    config = get_config()
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Reduce noise from libraries
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("gspread").setLevel(logging.WARNING)
    logging.getLogger("google").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)