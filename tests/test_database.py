import json
import pytest
import aiosqlite
from app.config.settings import settings
from app.models.models import Contact, EmailResult
from app.utils.cache import CacheManager

@pytest.mark.asyncio
async def test_cache_hits_and_misses(clean_db):
    cache = clean_db
    
    # Miss
    assert await cache.get_cached_companies("stripe.com") is None
    
    # Hit after set
    similar = ["adyen.com", "paypal.com"]
    await cache.set_cached_companies("stripe.com", similar)
    cached = await cache.get_cached_companies("stripe.com")
    assert cached == similar


@pytest.mark.asyncio
async def test_dynamic_cache_expirations(clean_db):
    cache = clean_db
    db_path = settings.DATABASE_PATH
    
    # 1. Stale company cache (31 days ago)
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "INSERT INTO company_cache (domain, similar_domains, updated_at) VALUES (?, ?, datetime('now', '-31 days'))",
            ("stripe.com", json.dumps(["adyen.com"]))
        )
        await db.commit()
    
    # Should report None due to 30 day TTL
    assert await cache.get_cached_companies("stripe.com") is None

    # 2. Fresh company cache (29 days ago)
    async with aiosqlite.connect(db_path) as db:
        await db.execute("DELETE FROM company_cache")
        await db.execute(
            "INSERT INTO company_cache (domain, similar_domains, updated_at) VALUES (?, ?, datetime('now', '-29 days'))",
            ("stripe.com", json.dumps(["adyen.com"]))
        )
        await db.commit()
    
    # Should hit successfully
    assert await cache.get_cached_companies("stripe.com") == ["adyen.com"]

    # 3. Stale contact cache (15 days ago)
    contacts = [{"first_name": "John", "last_name": "Doe", "job_title": "CEO", "company_domain": "stripe.com", "priority_score": 100}]
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "INSERT INTO contact_cache (domain, contacts, updated_at) VALUES (?, ?, datetime('now', '-15 days'))",
            ("stripe.com", json.dumps(contacts))
        )
        await db.commit()
    
    # Should report None due to 14 day TTL
    assert await cache.get_cached_contacts("stripe.com") is None

    # 4. Stale email cache (8 days ago)
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "INSERT INTO email_cache (key, email, confidence, status, source, updated_at) VALUES (?, ?, ?, ?, ?, datetime('now', '-8 days'))",
            ("john:doe:stripe.com", "john.doe@stripe.com", 99.0, "valid", "snov")
        )
        await db.commit()
        
    # Should report None due to 7 day TTL
    assert await cache.get_cached_email("john", "doe", "stripe.com") is None


@pytest.mark.asyncio
async def test_email_history_unique_constraints(clean_db):
    cache = clean_db
    
    # Init state
    assert not await cache.is_email_already_sent("outreach@stripe.com")
    
    # Log email once
    await cache.log_sent_email("outreach@stripe.com", "stripe.com", "Hello Stripe")
    assert await cache.is_email_already_sent("outreach@stripe.com")
    
    # Log email again (verifies UNIQUE + INSERT OR IGNORE protects from duplicate errors)
    await cache.log_sent_email("outreach@stripe.com", "stripe.com", "Duplicate Send Attempt")
    assert await cache.is_email_already_sent("outreach@stripe.com")
    
    # Ensure there's only one record in database for this email
    async with aiosqlite.connect(settings.DATABASE_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM email_history WHERE email = 'outreach@stripe.com'") as cursor:
            row = await cursor.fetchone()
            assert row[0] == 1
