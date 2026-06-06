import pytest
from app.pipeline.pipeline import OutreachPipeline

@pytest.mark.asyncio
async def test_pipeline_max_companies_limits(clean_db):
    pipeline = OutreachPipeline(clean_db)
    
    # We query openai.com which should return 4 mock competitors in level 3 fallback
    # Target domain + 4 competitors = 5 companies total
    # If we cap max_companies to 2, it should return 3 domains total (target + 2 competitors)
    domains = await pipeline.get_similar_companies("openai.com", max_companies=2)
    
    assert len(domains) == 3
    assert domains[0] == "openai.com"


@pytest.mark.asyncio
async def test_pipeline_max_contacts_limits(clean_db):
    pipeline = OutreachPipeline(clean_db)
    
    # Let's verify that harvesting contacts is capped to max_contacts
    # stripe.com returns 3 mock contacts in fallback registry.
    # openai.com returns 3 mock contacts in fallback registry.
    # Total = 6 contacts.
    # If we limit max_contacts to 3, it should return exactly 3 contacts total.
    domains = ["stripe.com", "openai.com"]
    contacts = await pipeline.get_contacts(domains, max_contacts=3)
    
    assert len(contacts) == 3
