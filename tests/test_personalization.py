import pytest
from unittest.mock import AsyncMock, patch
from app.models.models import Contact, EmailResult
from app.pipeline.pipeline import OutreachPipeline

@pytest.mark.asyncio
async def test_jinja_personalization_fallback(clean_db):
    pipeline = OutreachPipeline(clean_db)
    
    contact = Contact(first_name="Alice", last_name="Smith", job_title="CEO", company_domain="stripe.com")
    email_res = EmailResult(email="alice@stripe.com", confidence=95.0, status="valid", source="cache")
    
    # Run personalization with OPENROUTER_API_KEY = None
    records = await pipeline.prepare_outreach([(contact, email_res)])
    
    assert len(records) == 1
    rec = records[0]
    assert rec.subject == "Quick question for Stripe's CEO"
    assert "Hi Alice," in rec.body_text
    assert "Stripe" in rec.body_text
    assert "CEO" in rec.body_text
    assert "<br>" not in rec.body_text
    assert "<br>" in rec.body_html  # Formatted HTML breaks


@pytest.mark.asyncio
async def test_openrouter_ai_personalization_success(clean_db):
    pipeline = OutreachPipeline(clean_db)
    
    contact = Contact(first_name="Bob", last_name="Jones", job_title="CTO", company_domain="openai.com")
    email_res = EmailResult(email="bob@openai.com", confidence=90.0, status="valid", source="cache")
    
    mock_response = {
        "choices": [
            {
                "message": {
                    "content": '{"subject": "Custom AI Subject", "body": "Custom AI Body content."}'
                }
            }
        ]
    }
    
    # Mock settings.OPENROUTER_API_KEY and the httpx client request
    with patch("app.config.settings.settings.OPENROUTER_API_KEY", "sk-or-v1-mock-key"), \
         patch("app.config.settings.settings.OPENROUTER_MODEL", "google/gemini-2.5-flash"), \
         patch("httpx.AsyncClient.post") as mock_post:
        
        mock_post.return_value = AsyncMock(
            status_code=200,
            json=lambda: mock_response,
            raise_for_status=lambda: None
        )
        
        records = await pipeline.prepare_outreach([(contact, email_res)])
        
        assert len(records) == 1
        rec = records[0]
        assert rec.subject == "Custom AI Subject"
        assert rec.body_text == "Custom AI Body content."
        assert "Custom AI Body content." in rec.body_html
