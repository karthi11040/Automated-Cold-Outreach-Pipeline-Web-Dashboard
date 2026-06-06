from typing import Optional, List
from pydantic import BaseModel, Field, model_validator

class Contact(BaseModel):
    first_name: str
    last_name: str
    job_title: str
    linkedin_url: Optional[str] = None
    company_domain: str
    priority_score: int = Field(default=50)

    @model_validator(mode="after")
    def calculate_score(self) -> 'Contact':
        # If priority_score is 50 (default), calculate it based on job_title
        if self.priority_score == 50:
            title = self.job_title.lower()
            
            # Scoring Rules:
            # CEO = 100
            # CTO = 95
            # Founder/Co-Founder = 90
            # VP Engineering = 85
            # Head of Product / VP Product = 80
            # Others = 50
            if "ceo" in title or "chief executive" in title:
                self.priority_score = 100
            elif "cto" in title or "chief technology" in title:
                self.priority_score = 95
            elif "co-founder" in title or "cofounder" in title:
                self.priority_score = 90
            elif "founder" in title:
                self.priority_score = 90
            elif ("vp" in title or "vice president" in title) and "engineering" in title:
                self.priority_score = 85
            elif "head of product" in title or ("vp" in title or "vice president" in title) and "product" in title:
                self.priority_score = 80
        return self


    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class EmailResult(BaseModel):
    email: str
    confidence: Optional[float] = None
    status: str  # valid, catch-all, unknown, invalid, guessed
    source: str  # eazyreach, snov, pattern_generator, cache


class OutreachRecord(BaseModel):
    contact: Contact
    email_result: EmailResult
    subject: str
    body_text: str
    body_html: Optional[str] = None
    send_status: str = "pending"  # pending, sent, failed, skipped_duplicate, skipped_dry_run
    error_message: Optional[str] = None


class RunSummary(BaseModel):
    companies_processed: int = 0
    contacts_found: int = 0
    emails_verified: int = 0
    emails_sent: int = 0
    failures: int = 0
    cache_hits: int = 0
    duration_seconds: float = 0.0
