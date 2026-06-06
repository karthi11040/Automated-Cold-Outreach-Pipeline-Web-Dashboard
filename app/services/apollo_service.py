from abc import ABC, abstractmethod
from typing import List, Optional
import httpx
from app.config.settings import settings
from app.models.models import Contact
from app.utils.logger import logger

class BaseApolloService(ABC):
    @abstractmethod
    async def find_decision_makers(self, domain: str) -> List[Contact]:
        """Finds key decision makers at a specific company domain."""
        pass


class ProspeoService(BaseApolloService):
    """Level 1: Enterprise Primary Provider (Prospeo Prospect Search)."""

    def __init__(self, api_key: str = settings.PROSPEO_API_KEY):
        self.api_key = api_key

    async def find_decision_makers(self, domain: str) -> List[Contact]:
        if not self.api_key:
            logger.warning("Prospeo API key is missing. Falling back to next provider.")
            raise ValueError("Missing Prospeo credentials")

        logger.info(f"[Prospeo] Querying decision makers for {domain}...")
        url = "https://api.prospeo.io/v1/prospect-search"
        headers = {
            "Content-Type": "application/json",
            "X-KEY": self.api_key
        }
        payload = {
            "company_domain": domain,
            "titles": ["ceo", "cto", "founder", "vp engineering", "head of product"]
        }

        async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code == 429:
                logger.warning("Prospeo Rate Limited. Falling back.")
                raise httpx.HTTPStatusError("Rate Limit", request=response.request, response=response)
            response.raise_for_status()
            data = response.json()
            
            prospects = data.get("prospects", [])
            contacts = []
            for p in prospects:
                contacts.append(Contact(
                    first_name=p.get("first_name", ""),
                    last_name=p.get("last_name", ""),
                    job_title=p.get("title", ""),
                    linkedin_url=p.get("linkedin"),
                    company_domain=domain
                ))
            return contacts


class ApolloService(BaseApolloService):
    """Level 2: Fallback API Provider (Apollo.io Mixed People API Search)."""

    def __init__(self, api_key: str = settings.APOLLO_API_KEY):
        self.api_key = api_key
        # Target job titles to filter in search
        self.target_titles = [
            "ceo", "cto", "founder", "co-founder", "cofounder",
            "vp engineering", "vice president of engineering",
            "head of product", "vp product", "vice president of product"
        ]

    async def find_decision_makers(self, domain: str) -> List[Contact]:
        if not self.api_key:
            logger.warning("Apollo API key is missing. Falling back to mock contact provider.")
            raise ValueError("Missing Apollo credentials")

        logger.info(f"[Apollo.io] Querying decision makers for {domain}...")
        url = "https://api.apollo.io/v1/mixed_people/api_search"
        headers = {
            "Content-Type": "application/json",
            "Cache-Control": "no-cache"
        }
        payload = {
            "api_key": self.api_key,
            "q_organization_domains_list": [domain],
            "person_titles": self.target_titles,
            "per_page": 20
        }

        try:
            async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
                response = await client.post(url, json=payload, headers=headers)
                
                # Check for rate limit or auth issues explicitly
                if response.status_code == 429:
                    logger.warning("[Apollo.io] Rate limited (429). Falling back.")
                    raise ValueError("Apollo rate limit reached")
                elif response.status_code == 401:
                    logger.warning("[Apollo.io] Invalid API credentials. Falling back.")
                    raise ValueError("Apollo credentials unauthorized")
                
                response.raise_for_status()
                data = response.json()
                
                people = data.get("people", [])
                contacts = []
                for person in people:
                    # Clean up data and map to Contact model
                    first_name = person.get("first_name", "").strip()
                    last_name = person.get("last_name", "").strip()
                    job_title = person.get("title", "").strip()
                    linkedin_url = person.get("linkedin_url")
                    
                    if not first_name:
                        first_name = person.get("name", "").split()[0] if person.get("name") else "Unknown"
                    
                    contacts.append(Contact(
                        first_name=first_name,
                        last_name=last_name,
                        job_title=job_title,
                        linkedin_url=linkedin_url,
                        company_domain=domain
                    ))
                
                logger.info(f"[Apollo.io] Found {len(contacts)} contacts for {domain}")
                return contacts
                
        except Exception as e:
            logger.error(f"[Apollo.io] API request failed for {domain}: {e}. Falling back.")
            raise


class MockContactProvider(BaseApolloService):
    """Level 3: Offline Tertiary Provider (Local generated contacts for demos)."""

    # Realistic mock decision makers for well-known domains
    KNOWN_MOCKS = {
        "stripe.com": [
            {"first_name": "Patrick", "last_name": "Collison", "job_title": "Co-Founder & CEO", "linkedin_url": "https://linkedin.com/in/patrickcollison"},
            {"first_name": "John", "last_name": "Collison", "job_title": "Co-Founder & President", "linkedin_url": "https://linkedin.com/in/johncollison"},
            {"first_name": "David", "last_name": "Singleton", "job_title": "Chief Technology Officer", "linkedin_url": "https://linkedin.com/in/davidsingleton"}
        ],
        "openai.com": [
            {"first_name": "Sam", "last_name": "Altman", "job_title": "Chief Executive Officer", "linkedin_url": "https://linkedin.com/in/samaltman"},
            {"first_name": "Greg", "last_name": "Brockman", "job_title": "President & Co-Founder", "linkedin_url": "https://linkedin.com/in/gregbrockman"},
            {"first_name": "Mira", "last_name": "Murati", "job_title": "Chief Technology Officer", "linkedin_url": "https://linkedin.com/in/miramurati"}
        ],
        "anthropic.com": [
            {"first_name": "Dario", "last_name": "Amodei", "job_title": "Co-Founder & CEO", "linkedin_url": "https://linkedin.com/in/darioamodei"},
            {"first_name": "Daniela", "last_name": "Amodei", "job_title": "Co-Founder & President", "linkedin_url": "https://linkedin.com/in/danielaamodei"},
            {"first_name": "Jared", "last_name": "Kaplan", "job_title": "Co-Founder & VP Engineering", "linkedin_url": "https://linkedin.com/in/jaredkaplan"}
        ]
    }

    async def find_decision_makers(self, domain: str) -> List[Contact]:
        logger.info(f"[Mock Contacts] Generating mock decision makers for {domain}...")
        clean_domain = domain.lower().strip()
        
        # Check if it is a known company
        for key, contacts_data in self.KNOWN_MOCKS.items():
            if key in clean_domain:
                logger.info(f"[Mock Contacts] Found {len(contacts_data)} known contacts in local mock registry.")
                return [Contact(company_domain=domain, **c) for c in contacts_data]
        
        # Generic fallback generator
        brand_name = clean_domain.split(".")[0].capitalize()
        generic_contacts = [
            {"first_name": "Alex", "last_name": "Carter", "job_title": "Founder & CEO", "linkedin_url": f"https://linkedin.com/in/alexcarter-{brand_name.lower()}"},
            {"first_name": "Taylor", "last_name": "Brooks", "job_title": "Chief Technology Officer", "linkedin_url": f"https://linkedin.com/in/taylorbrooks-{brand_name.lower()}"},
            {"first_name": "Morgan", "last_name": "Lee", "job_title": "VP of Product", "linkedin_url": f"https://linkedin.com/in/morganlee-{brand_name.lower()}"}
        ]
        
        logger.info(f"[Mock Contacts] Generated {len(generic_contacts)} generic contacts for brand '{brand_name}'.")
        return [Contact(company_domain=domain, **c) for c in generic_contacts]
