import os
import json
from datetime import datetime
from typing import Optional, List
import aiosqlite
from app.config.settings import settings
from app.models.models import Contact, EmailResult
from app.utils.logger import logger

class CacheManager:
    def __init__(self, db_path: str = settings.DATABASE_PATH):
        self.db_path = db_path
        db_dir = os.path.dirname(self.db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

    async def initialize_db(self):
        """Initializes database tables with unique constraints."""
        async with aiosqlite.connect(self.db_path) as db:
            # Company cache table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS company_cache (
                    domain TEXT PRIMARY KEY,
                    similar_domains TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Contact cache table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS contact_cache (
                    domain TEXT PRIMARY KEY,
                    contacts TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Email resolution cache table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS email_cache (
                    key TEXT PRIMARY KEY,
                    email TEXT,
                    confidence REAL,
                    status TEXT,
                    source TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Email send history table (UNIQUE email constraint enforced)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS email_history (
                    email TEXT PRIMARY KEY UNIQUE,
                    domain TEXT,
                    subject TEXT,
                    sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT
                )
            """)
            # Search run history table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS search_history (
                    task_id TEXT PRIMARY KEY,
                    domain TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    max_companies INTEGER,
                    max_contacts INTEGER,
                    dry_run INTEGER,
                    status TEXT,
                    companies_found INTEGER DEFAULT 0,
                    contacts_found INTEGER DEFAULT 0,
                    emails_verified INTEGER DEFAULT 0,
                    emails_sent INTEGER DEFAULT 0,
                    cache_hits INTEGER DEFAULT 0,
                    error_message TEXT
                )
            """)
            await db.commit()
        logger.debug("SQLite database initialized successfully.")

    # 1. Company Cache operations (30 days expiry)
    async def get_cached_companies(self, domain: str) -> Optional[List[str]]:
        expiry_days = settings.CACHE_EXPIRY_COMPANIES
        query = f"""
            SELECT similar_domains FROM company_cache 
            WHERE domain = ? AND updated_at >= datetime('now', '-{expiry_days} days')
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute(query, (domain,)) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        logger.debug(f"Cache hit for similar companies of {domain}")
                        return json.loads(row[0])
        except Exception as e:
            logger.error(f"Error reading company cache: {e}")
        return None

    async def set_cached_companies(self, domain: str, similar_domains: List[str]):
        query = """
            INSERT OR REPLACE INTO company_cache (domain, similar_domains, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(query, (domain, json.dumps(similar_domains)))
                await db.commit()
                logger.debug(f"Cached {len(similar_domains)} similar companies for {domain}")
        except Exception as e:
            logger.error(f"Error writing company cache: {e}")

    # 2. Contact Cache operations (14 days expiry)
    async def get_cached_contacts(self, domain: str) -> Optional[List[Contact]]:
        expiry_days = settings.CACHE_EXPIRY_CONTACTS
        query = f"""
            SELECT contacts FROM contact_cache 
            WHERE domain = ? AND updated_at >= datetime('now', '-{expiry_days} days')
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute(query, (domain,)) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        logger.debug(f"Cache hit for contacts of {domain}")
                        raw_contacts = json.loads(row[0])
                        return [Contact(**c) for c in raw_contacts]
        except Exception as e:
            logger.error(f"Error reading contact cache: {e}")
        return None

    async def set_cached_contacts(self, domain: str, contacts: List[Contact]):
        query = """
            INSERT OR REPLACE INTO contact_cache (domain, contacts, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        """
        try:
            raw_contacts = [c.model_dump() for c in contacts]
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(query, (domain, json.dumps(raw_contacts)))
                await db.commit()
                logger.debug(f"Cached {len(contacts)} contacts for {domain}")
        except Exception as e:
            logger.error(f"Error writing contact cache: {e}")

    # 3. Email Cache operations (7 days expiry)
    def _make_email_key(self, first_name: str, last_name: str, domain: str) -> str:
        return f"{first_name.strip().lower()}:{last_name.strip().lower()}:{domain.strip().lower()}"

    async def get_cached_email(self, first_name: str, last_name: str, domain: str) -> Optional[EmailResult]:
        expiry_days = settings.CACHE_EXPIRY_EMAILS
        key = self._make_email_key(first_name, last_name, domain)
        query = f"""
            SELECT email, confidence, status, source FROM email_cache 
            WHERE key = ? AND updated_at >= datetime('now', '-{expiry_days} days')
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute(query, (key,)) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        logger.debug(f"Cache hit for email of {first_name} {last_name} ({domain})")
                        return EmailResult(
                            email=row[0],
                            confidence=row[1],
                            status=row[2],
                            source="cache"
                        )
        except Exception as e:
            logger.error(f"Error reading email cache: {e}")
        return None

    async def set_cached_email(self, first_name: str, last_name: str, domain: str, result: EmailResult):
        key = self._make_email_key(first_name, last_name, domain)
        query = """
            INSERT OR REPLACE INTO email_cache (key, email, confidence, status, source, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(query, (
                    key,
                    result.email,
                    result.confidence,
                    result.status,
                    result.source
                ))
                await db.commit()
                logger.debug(f"Cached resolved email for {first_name} {last_name} ({domain})")
        except Exception as e:
            logger.error(f"Error writing email cache: {e}")

    # 4. Email Outreach History operations (Permanent UNIQUE emails)
    async def is_email_already_sent(self, email: str) -> bool:
        query = "SELECT 1 FROM email_history WHERE email = ?"
        try:
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute(query, (email.strip().lower(),)) as cursor:
                    row = await cursor.fetchone()
                    return row is not None
        except Exception as e:
            logger.error(f"Error checking email history: {e}")
        return False

    async def log_sent_email(self, email: str, domain: str, subject: str, status: str = "sent"):
        sent_at_local = datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")
        query = """
            INSERT OR IGNORE INTO email_history (email, domain, subject, sent_at, status)
            VALUES (?, ?, ?, ?, ?)
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(query, (
                    email.strip().lower(),
                    domain.strip().lower(),
                    subject,
                    sent_at_local,
                    status
                ))
                await db.commit()
                logger.debug(f"Logged sent email in history: {email}")
        except Exception as e:
            logger.error(f"Error writing email send history: {e}")
            
    # 5. Search Run History operations
    async def log_search_run(self, task_id: str, domain: str, max_companies: int, max_contacts: int, dry_run: bool):
        created_at_local = datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")
        query = """
            INSERT OR REPLACE INTO search_history (
                task_id, domain, created_at, max_companies, max_contacts, dry_run, status,
                companies_found, contacts_found, emails_verified, emails_sent, cache_hits, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, 'running', 0, 0, 0, 0, 0, NULL)
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(query, (
                    task_id,
                    domain,
                    created_at_local,
                    max_companies,
                    max_contacts,
                    1 if dry_run else 0
                ))
                await db.commit()
                logger.debug(f"Logged search run starting for domain {domain} with task_id {task_id}")
        except Exception as e:
            logger.error(f"Error logging search run starting: {e}")

    async def update_search_run_status(
        self, 
        task_id: str, 
        status: str, 
        companies_found: int = 0, 
        contacts_found: int = 0, 
        emails_verified: int = 0, 
        emails_sent: int = 0, 
        cache_hits: int = 0, 
        error_message: str = None
    ):
        query = """
            UPDATE search_history SET 
                status = ?,
                companies_found = MAX(companies_found, ?),
                contacts_found = MAX(contacts_found, ?),
                emails_verified = MAX(emails_verified, ?),
                emails_sent = MAX(emails_sent, ?),
                cache_hits = MAX(cache_hits, ?),
                error_message = COALESCE(?, error_message)
            WHERE task_id = ?
        """
        try:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute(query, (
                    status,
                    companies_found,
                    contacts_found,
                    emails_verified,
                    emails_sent,
                    cache_hits,
                    error_message,
                    task_id
                ))
                await db.commit()
                logger.debug(f"Updated search run status for {task_id} to {status}")
        except Exception as e:
            logger.error(f"Error updating search run status: {e}")

    async def clear_cache(self):
        """Clears the company, contact, and email resolution caches (leaves send history)."""
        try:
            async with aiosqlite.connect(self.db_path) as db:
                await db.execute("DELETE FROM company_cache")
                await db.execute("DELETE FROM contact_cache")
                await db.execute("DELETE FROM email_cache")
                await db.commit()
                logger.info("Caches cleared successfully.")
        except Exception as e:
            logger.error(f"Error clearing caches: {e}")
