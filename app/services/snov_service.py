import time
from abc import ABC, abstractmethod
from typing import Optional
import httpx
from app.config.settings import settings
from app.models.models import Contact, EmailResult
from app.utils.logger import logger

class BaseSnovService(ABC):
    @abstractmethod
    async def find_and_verify_email(self, contact: Contact) -> Optional[EmailResult]:
        """Resolves and verifies an email address for a given contact."""
        pass


class EazyreachService(BaseSnovService):
    """Level 1: Enterprise Primary Provider (Eazyreach Email Enrichment)."""

    def __init__(self, api_key: str = settings.EAZYREACH_API_KEY):
        self.api_key = api_key

    async def find_and_verify_email(self, contact: Contact) -> Optional[EmailResult]:
        if not self.api_key:
            logger.warning("Eazyreach API key is missing. Falling back to next provider.")
            raise ValueError("Missing Eazyreach credentials")

        logger.info(f"[Eazyreach] Resolving email for {contact.full_name} ({contact.company_domain})...")
        url = "https://api.eazyreach.com/v1/enrich"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "first_name": contact.first_name,
            "last_name": contact.last_name,
            "domain": contact.company_domain
        }

        async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code == 429:
                logger.warning("Eazyreach Rate Limited. Falling back.")
                raise httpx.HTTPStatusError("Rate Limit", request=response.request, response=response)
            response.raise_for_status()
            data = response.json()
            
            email = data.get("email")
            if email:
                return EmailResult(
                    email=email,
                    confidence=data.get("score"),
                    status=data.get("status", "valid"),
                    source="eazyreach"
                )
            return None


class SnovService(BaseSnovService):
    """Level 2: Fallback API Provider (Snov.io Email Finder v1)."""

    # In-memory OAuth2 token cache
    _token: Optional[str] = None
    _token_expiry: float = 0.0

    def __init__(self, client_id: str = settings.SNOV_USER_ID, client_secret: str = settings.SNOV_SECRET):
        self.client_id = client_id
        self.client_secret = client_secret

    async def _get_access_token(self) -> str:
        """Retrieves or refreshes cached Snov.io OAuth2 access token."""
        now = time.time()
        # If token is still fresh (with 1 minute buffer), return it
        if self._token and self._token_expiry > now + 60:
            return self._token

        logger.info("[Snov.io] Refreshing OAuth2 access token...")
        url = "https://api.snov.io/v1/oauth/access_token"
        payload = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret
        }

        async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
            response = await client.post(url, json=payload)
            if response.status_code == 401 or response.status_code == 400:
                logger.warning("[Snov.io] Unauthorized API credentials. Falling back.")
                raise ValueError("Snov.io credentials unauthorized")
            response.raise_for_status()
            data = response.json()
            
            self._token = data.get("access_token")
            expires_in = data.get("expires_in", 3600)
            self._token_expiry = now + expires_in
            
            if not self._token:
                raise ValueError("Snov.io response missing access token")
                
            return self._token

    async def find_and_verify_email(self, contact: Contact) -> Optional[EmailResult]:
        if not self.client_id or not self.client_secret:
            logger.warning("Snov.io credentials missing. Falling back to local pattern generator.")
            raise ValueError("Missing Snov.io credentials")

        try:
            token = await self._get_access_token()
        except Exception as e:
            logger.error(f"[Snov.io] Authentication failed: {e}. Falling back.")
            raise

        url = "https://api.snov.io/v1/get-emails-from-names"
        headers = {
            "Authorization": f"Bearer {token}"
        }
        # Snov.io API /v1/get-emails-from-names requires x-www-form-urlencoded
        payload = {
            "firstName": contact.first_name,
            "lastName": contact.last_name,
            "domain": contact.company_domain
        }

        logger.info(f"[Snov.io] Querying email for {contact.full_name} ({contact.company_domain})...")

        try:
            async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
                response = await client.post(url, data=payload, headers=headers)
                
                if response.status_code == 429:
                    logger.warning("[Snov.io] Rate limited (429). Falling back.")
                    raise ValueError("Snov.io rate limit reached")
                
                response.raise_for_status()
                data = response.json()
                
                if not data.get("success"):
                    logger.warning(f"[Snov.io] API returned success=false for {contact.full_name}: {data.get('message')}")
                    return None
                
                # Snov.io returns data nested inside "data"
                res_data = data.get("data", {})
                
                email = None
                confidence = None
                status = "unknown"
                
                if res_data:
                    # Parse direct email field
                    if "email" in res_data:
                        email = res_data["email"]
                    
                    # Parse nested list "emails"
                    elif "emails" in res_data and isinstance(res_data["emails"], list) and len(res_data["emails"]) > 0:
                        first_email = res_data["emails"][0]
                        email = first_email.get("email")
                        confidence = first_email.get("probability") or first_email.get("confidence")
                        status = first_email.get("validityStatus") or first_email.get("status") or "unknown"
                    
                    # Merge root-level validity stats if found
                    if "status" in res_data:
                        status = res_data["status"]
                    elif "validityStatus" in res_data:
                        status = res_data["validityStatus"]
                        
                    if "probability" in res_data:
                        confidence = float(res_data["probability"])
                    elif "confidence" in res_data:
                        confidence = float(res_data["confidence"])
                
                if email:
                    logger.info(f"[Snov.io] Resolved email: {email} (status: {status}, confidence: {confidence}%)")
                    return EmailResult(
                        email=email,
                        confidence=confidence,
                        status=status,
                        source="snov"
                    )
                else:
                    logger.warning(f"[Snov.io] Could not resolve email for {contact.full_name}")
                    return None
                    
        except Exception as e:
            logger.error(f"[Snov.io] Request failed for {contact.full_name}: {e}. Falling back.")
            raise


class EmailPatternGenerator(BaseSnovService):
    """Level 3: Offline Tertiary Provider (Local email generator for testing/demos)."""

    async def find_and_verify_email(self, contact: Contact) -> Optional[EmailResult]:
        logger.info(f"[Local Guess] Generating local pattern-guessed email for {contact.full_name} ({contact.company_domain})...")
        
        first = contact.first_name.lower().strip()
        last = contact.last_name.lower().strip()
        domain = contact.company_domain.lower().strip()
        
        # We can simulate common corporate patterns:
        # Standard corporate defaults:
        # 1. first.last@domain.com
        # 2. first@domain.com
        # 3. first_initial + last@domain.com
        
        # Let's use first.last@domain.com as a primary robust corporate guess
        guessed_email = f"{first}.{last}@{domain}"
        
        # Special cases for famous domains (to look ultra realistic)
        if "stripe" in domain:
            # stripe uses first@stripe.com or first_initial+last@stripe.com
            # Let's say: patrick@stripe.com
            if first in ("patrick", "john", "david"):
                guessed_email = f"{first}@{domain}"
        elif "openai" in domain:
            # openai uses first_initial+last@openai.com or first.last@openai.com
            if first == "sam":
                guessed_email = f"sam@{domain}"
            elif first == "greg":
                guessed_email = f"greg@{domain}"
                
        logger.info(f"[Local Guess] Generated email: {guessed_email}")
        return EmailResult(
            email=guessed_email,
            confidence=60.0,
            status="guessed",
            source="pattern_generator"
        )
