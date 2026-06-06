from abc import ABC, abstractmethod
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional
import aiosmtplib
from app.config.settings import settings
from app.utils.logger import logger

class BaseEmailService(ABC):
    @abstractmethod
    async def send_email(self, recipient: str, subject: str, body_text: str, body_html: Optional[str] = None) -> bool:
        """Sends a personalized email to the recipient."""
        pass


class BrevoProvider(BaseEmailService):
    """Level 1: Enterprise Primary Provider (Brevo SMTP Relay)."""

    def __init__(self, api_key: str = settings.BREVO_API_KEY, sender_email: str = settings.BREVO_SMTP_EMAIL):
        self.api_key = api_key
        self.sender_email = sender_email
        self.smtp_server = "smtp-relay.brevo.com"
        self.smtp_port = 587

    async def send_email(self, recipient: str, subject: str, body_text: str, body_html: Optional[str] = None) -> bool:
        if not self.api_key or not self.sender_email:
            logger.warning("Brevo credentials (BREVO_API_KEY or BREVO_SMTP_EMAIL) missing. Falling back.")
            raise ValueError("Missing Brevo credentials")

        logger.info(f"[Brevo SMTP] Sending email to {recipient}...")
        
        # Build MIMEMultipart message
        message = MIMEMultipart("alternative")
        message["From"] = self.sender_email
        message["To"] = recipient
        message["Subject"] = subject

        message.attach(MIMEText(body_text, "plain"))
        if body_html:
            message.attach(MIMEText(body_html, "html"))

        try:
            # Username for Brevo SMTP is the registered account email, password is the API key
            await aiosmtplib.send(
                message,
                hostname=self.smtp_server,
                port=self.smtp_port,
                username=self.sender_email,
                password=self.api_key,
                use_tls=False,
                start_tls=True,
                timeout=settings.API_TIMEOUT
            )
            logger.info(f"[Brevo SMTP] Email successfully sent to {recipient}")
            return True
        except Exception as e:
            logger.error(f"[Brevo SMTP] Failed to send email to {recipient}: {e}")
            raise


class GmailProvider(BaseEmailService):
    """Level 2: Fallback API Provider (Gmail SMTP Relay with App Passwords)."""

    def __init__(self, username: str = settings.SMTP_EMAIL, password: str = settings.SMTP_PASSWORD):
        self.username = username
        self.password = password
        self.smtp_server = settings.SMTP_SERVER
        self.smtp_port = settings.SMTP_PORT

    async def send_email(self, recipient: str, subject: str, body_text: str, body_html: Optional[str] = None) -> bool:
        if not self.username or not self.password:
            logger.warning("Gmail SMTP credentials (SMTP_EMAIL or SMTP_PASSWORD) missing. Falling back.")
            raise ValueError("Missing Gmail credentials")

        logger.info(f"[Gmail SMTP] Sending email to {recipient}...")
        
        # Build MIMEMultipart message
        message = MIMEMultipart("alternative")
        message["From"] = self.username
        message["To"] = recipient
        message["Subject"] = subject

        message.attach(MIMEText(body_text, "plain"))
        if body_html:
            message.attach(MIMEText(body_html, "html"))

        try:
            await aiosmtplib.send(
                message,
                hostname=self.smtp_server,
                port=self.smtp_port,
                username=self.username,
                password=self.password,
                use_tls=False,
                start_tls=True,
                timeout=settings.API_TIMEOUT
            )
            logger.info(f"[Gmail SMTP] Email successfully sent to {recipient}")
            return True
        except Exception as e:
            logger.error(f"[Gmail SMTP] Failed to send email to {recipient}: {e}")
            raise


class MockEmailProvider(BaseEmailService):
    """Level 3: Offline Tertiary Provider (Simulated email logging for dry-runs)."""

    def __init__(self, sender_email: str = "outbound@mock-outreach.com"):
        self.sender_email = sender_email

    async def send_email(self, recipient: str, subject: str, body_text: str, body_html: Optional[str] = None) -> bool:
        logger.info(f"[Mock SMTP] [DRY RUN] Sending email to {recipient}")
        logger.debug(f"[Mock SMTP] Subject: {subject}")
        logger.debug(f"[Mock SMTP] Plaintext Body:\n{body_text}")
        if body_html:
            logger.debug(f"[Mock SMTP] HTML Body:\n{body_html}")
        return True


def get_email_provider(provider_type: str = settings.EMAIL_PROVIDER) -> BaseEmailService:
    """Factory to get the appropriate email service provider, automatically resolving fallbacks."""
    provider_type = provider_type.lower().strip()
    
    # Force Mock if dry run is global or mock is specified
    if provider_type == "mock" or settings.DRY_RUN:
        logger.info("[Email Factory] Initializing MockEmailProvider (Dry Run).")
        return MockEmailProvider()

    if provider_type == "brevo":
        try:
            return BrevoProvider()
        except ValueError:
            logger.info("[Email Factory] Brevo setup failed. Falling back to Gmail SMTP...")
            provider_type = "gmail"

    if provider_type == "gmail":
        try:
            return GmailProvider()
        except ValueError:
            logger.warning("[Email Factory] Gmail SMTP setup failed. Falling back to Mock Outbox (Resilient Mode).")
            return MockEmailProvider()

    logger.warning(f"[Email Factory] Unknown provider type '{provider_type}'. Initializing MockEmailProvider.")
    return MockEmailProvider()
