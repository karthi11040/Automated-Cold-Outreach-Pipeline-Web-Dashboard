import os
import pytest
import pytest_asyncio
from app.config.settings import settings
from app.utils.cache import CacheManager

@pytest.fixture(scope="session", autouse=True)
def override_settings():
    """Overrides default settings for safe test execution without firing real API requests."""
    settings.EMAIL_PROVIDER = "mock"
    settings.DRY_RUN = True
    settings.SMTP_SEND_DELAY = 0.0  # Speed up tests
    
    # Save original database path
    original_db = settings.DATABASE_PATH
    
    # Set up test database path
    test_db = os.path.join("data", "test_outreach_cache.db")
    settings.DATABASE_PATH = test_db
    
    yield
    
    # Cleanup test database file if it exists
    if os.path.exists(test_db):
        try:
            os.remove(test_db)
        except OSError:
            pass
            
    settings.DATABASE_PATH = original_db

@pytest_asyncio.fixture
async def clean_db():
    """Provides an initialized and empty test database."""
    # Ensure database file starts empty
    test_db = settings.DATABASE_PATH
    if os.path.exists(test_db):
        try:
            os.remove(test_db)
        except OSError:
            pass
            
    cache_mgr = CacheManager(test_db)
    await cache_mgr.initialize_db()
    
    yield cache_mgr
    
    # Cleanup after test runs
    if os.path.exists(test_db):
        try:
            os.remove(test_db)
        except OSError:
            pass
