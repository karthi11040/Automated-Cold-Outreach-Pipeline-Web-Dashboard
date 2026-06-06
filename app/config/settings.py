import os
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Primary Providers (Level 1)
    OCEAN_IO_API_KEY: Optional[str] = None
    PROSPEO_API_KEY: Optional[str] = None
    EAZYREACH_API_KEY: Optional[str] = None
    BREVO_API_KEY: Optional[str] = None
    BREVO_SMTP_EMAIL: Optional[str] = None
    OPENROUTER_API_KEY: Optional[str] = None
    OPENROUTER_MODEL: str = "google/gemini-2.5-flash"

    # Secondary Providers (Level 2)
    SERPAPI_KEY: Optional[str] = None
    APOLLO_API_KEY: Optional[str] = None
    SNOV_USER_ID: Optional[str] = None
    SNOV_SECRET: Optional[str] = None
    
    # SMTP Configuration (Gmail fallback or primary)
    SMTP_EMAIL: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_SERVER: str = "smtp.gmail.com"
    SMTP_PORT: int = 587

    # Pipeline Settings
    EMAIL_PROVIDER: str = "gmail"  # gmail, brevo, mock
    DRY_RUN: bool = False
    MAX_COMPANIES: int = 5
    MAX_CONTACTS: int = 20
    SMTP_SEND_DELAY: float = 1.5
    API_TIMEOUT: float = 10.0

    # Cache Expirations (in days)
    CACHE_EXPIRY_COMPANIES: int = 30
    CACHE_EXPIRY_CONTACTS: int = 14
    CACHE_EXPIRY_EMAILS: int = 7

    # API Retry configuration
    MAX_RETRIES: int = 3
    BACKOFF_FACTOR: float = 2.0

    # Database Path
    DATABASE_PATH: str = os.path.join("data", "outreach_cache.db")

    # Log Configuration
    LOG_FILE: str = os.path.join("logs", "outreach.log")
    LOG_LEVEL: str = "INFO"

    # SettingsConfigDict specifies loading from .env
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

# Load global settings instance
settings = Settings()
