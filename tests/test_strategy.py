import pytest
from app.models.models import Contact
from app.services.serp_service import OceanIoService, SerpService, LocalCompanyService
from app.services.apollo_service import ProspeoService, ApolloService, MockContactProvider
from app.services.snov_service import EazyreachService, SnovService, EmailPatternGenerator
from app.services.email_service import get_email_provider, BrevoProvider, GmailProvider, MockEmailProvider

@pytest.mark.asyncio
async def test_company_discovery_fallbacks(clean_db):
    # 1. OceanIoService should raise ValueError without key
    ocean = OceanIoService(api_key=None)
    with pytest.raises(ValueError):
        await ocean.find_similar_companies("stripe.com")

    # 2. SerpService should raise ValueError without key
    serp = SerpService(api_key=None)
    with pytest.raises(ValueError):
        await serp.find_similar_companies("stripe.com")

    # 3. LocalCompanyService (Level 3) should work offline
    local = LocalCompanyService()
    results = await local.find_similar_companies("stripe.com")
    assert len(results) > 0
    assert "adyen.com" in results


@pytest.mark.asyncio
async def test_contact_discovery_fallbacks():
    # 1. ProspeoService should raise ValueError without key
    prospeo = ProspeoService(api_key=None)
    with pytest.raises(ValueError):
        await prospeo.find_decision_makers("openai.com")

    # 2. ApolloService should raise ValueError without key
    apollo = ApolloService(api_key=None)
    with pytest.raises(ValueError):
        await apollo.find_decision_makers("openai.com")

    # 3. MockContactProvider (Level 3) should generate mock contacts offline
    mock = MockContactProvider()
    contacts = await mock.find_decision_makers("openai.com")
    assert len(contacts) > 0
    assert any(c.first_name == "Sam" and c.last_name == "Altman" for c in contacts)


@pytest.mark.asyncio
async def test_email_resolution_fallbacks():
    # 1. EazyreachService should raise ValueError without key
    eazy = EazyreachService(api_key=None)
    contact = Contact(first_name="Sam", last_name="Altman", job_title="CEO", company_domain="openai.com")
    with pytest.raises(ValueError):
        await eazy.find_and_verify_email(contact)

    # 2. SnovService should raise ValueError without keys
    snov = SnovService(client_id=None, client_secret=None)
    with pytest.raises(ValueError):
        await snov.find_and_verify_email(contact)

    # 3. EmailPatternGenerator (Level 3) should guess email addresses offline
    generator = EmailPatternGenerator()
    res = await generator.find_and_verify_email(contact)
    assert res is not None
    assert res.email == "sam@openai.com"  # Specific mock rule for Sam Altman
    assert res.status == "guessed"


def test_email_provider_factory():
    # If provider is mock, factory should return MockEmailProvider
    p = get_email_provider("mock")
    assert isinstance(p, MockEmailProvider)

    # If provider is brevo but credentials are missing, should fallback to Gmail
    # Since SMTP_EMAIL/SMTP_PASSWORD are also missing in test run, should fallback to Mock
    p2 = get_email_provider("brevo")
    assert isinstance(p2, MockEmailProvider)
