import urllib.parse
from abc import ABC, abstractmethod
from typing import List, Set
import httpx
import tldextract
from app.config.settings import settings
from app.utils.logger import logger

class BaseSerpService(ABC):
    @abstractmethod
    async def find_similar_companies(self, domain: str) -> List[str]:
        """Finds competitor and similar company domains for the given domain."""
        pass


class OceanIoService(BaseSerpService):
    """Level 1: Enterprise Primary Provider (Ocean.io lookalike search)."""
    
    def __init__(self, api_key: str = settings.OCEAN_IO_API_KEY):
        self.api_key = api_key
        
    async def find_similar_companies(self, domain: str) -> List[str]:
        if not self.api_key:
            logger.warning("Ocean.io API key is missing. Falling back to next provider.")
            raise ValueError("Missing Ocean.io credentials")
            
        logger.info(f"[Ocean.io] Querying lookalikes for {domain}...")
        url = "https://api.ocean.io/v1/companies/lookalike"
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"domain": domain, "limit": settings.MAX_COMPANIES}
        
        async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
            response = await client.post(url, json=payload, headers=headers)
            if response.status_code == 429:
                logger.warning("Ocean.io Rate Limited. Falling back.")
                raise httpx.HTTPStatusError("Rate Limit", request=response.request, response=response)
            response.raise_for_status()
            data = response.json()
            # Parse result domains
            companies = data.get("companies", [])
            domains = [c.get("domain") for c in companies if c.get("domain")]
            return [d for d in domains if d != domain]


class SerpService(BaseSerpService):
    """Level 2: Fallback API Provider (SerpAPI Multi-Query Competitor Search)."""
    
    # Common directories and platforms we want to ignore in domain extraction
    DOMAIN_BLACKLIST: Set[str] = {
        "linkedin.com", "crunchbase.com", "github.com", "twitter.com", 
        "facebook.com", "youtube.com", "medium.com", "wikipedia.org", 
        "instagram.com", "pinterest.com", "reddit.com", "glassdoor.com",
        "g2.com", "capterra.com", "trustradius.com", "google.com",
        "apple.com", "microsoft.com", "amazon.com", "yahoo.com",
        "zoominfo.com", "pitchbook.com", "ycombinator.com", "producthunt.com"
    }

    def __init__(self, api_key: str = settings.SERPAPI_KEY):
        self.api_key = api_key

    def _extract_brand_name(self, domain: str) -> str:
        """Extracts a readable brand name from a domain (e.g. openai.com -> openai)."""
        ext = tldextract.extract(domain)
        return ext.domain or domain

    def _clean_domain(self, url: str) -> Optional[str]:
        """Extracts and sanitizes a primary domain from a search result URL."""
        try:
            parsed = urllib.parse.urlparse(url)
            netloc = parsed.netloc.lower()
            if netloc.startswith("www."):
                netloc = netloc[4:]
            
            # Use tldextract to get the root domain
            ext = tldextract.extract(netloc)
            if not ext.domain or not ext.suffix:
                return None
            
            root_domain = f"{ext.domain}.{ext.suffix}"
            if root_domain in self.DOMAIN_BLACKLIST:
                return None
            return root_domain
        except Exception:
            return None

    async def _search_query(self, client: httpx.AsyncClient, query: str) -> List[str]:
        """Runs a single search query on SerpAPI."""
        url = "https://serpapi.com/search"
        params = {
            "engine": "google",
            "q": query,
            "api_key": self.api_key,
            "num": 10
        }
        
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            organic_results = data.get("organic_results", [])
            
            domains = []
            for result in organic_results:
                link = result.get("link")
                if link:
                    domain = self._clean_domain(link)
                    if domain:
                        domains.append(domain)
            return domains
        except Exception as e:
            logger.error(f"[SerpAPI] Search failed for query '{query}': {e}")
            return []

    async def find_similar_companies(self, domain: str) -> List[str]:
        if not self.api_key:
            logger.warning("SerpAPI key is missing. Falling back to local offline search.")
            raise ValueError("Missing SerpAPI credentials")

        brand = self._extract_brand_name(domain)
        queries = [
            f"{brand} competitors",
            f"{brand} alternatives",
            f"companies similar to {brand}"
        ]
        
        logger.info(f"[SerpAPI] Querying search engines concurrently for similar companies to {domain}...")
        
        # Concurrently fire search requests
        async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
            tasks = [self._search_query(client, q) for q in queries]
            results = await asyncio_gather_wrapper(tasks)
            
        # Merge, deduplicate, and preserve relevance order
        seen = {domain}  # Exclude original domain
        unique_domains = []
        
        # Loop through search results interleaving them to balance query signals
        max_len = max(len(r) for r in results) if results else 0
        for i in range(max_len):
            for result_list in results:
                if i < len(result_list):
                    d = result_list[i]
                    if d not in seen:
                        seen.add(d)
                        unique_domains.append(d)
                        
        logger.info(f"[SerpAPI] Discovered {len(unique_domains)} similar domains for {domain}")
        return unique_domains


class LocalCompanyService(BaseSerpService):
    """Level 3: Offline Tertiary Provider (Local mock database for demos & testing)."""

    MOCK_COMPETITORS = {
        "openai.com": ["anthropic.com", "cohere.com", "mistral.ai", "google.com", "meta.ai"],
        "stripe.com": ["adyen.com", "paypal.com", "checkout.com", "squareups.com", "braintreepayments.com"],
        "stripe": ["adyen.com", "paypal.com", "checkout.com", "squareups.com"],
        "openai": ["anthropic.com", "cohere.com", "mistral.ai", "google.com"],
        "salesforce.com": ["hubspot.com", "zoho.com", "pipedrive.com", "microsoft.com"],
        "slack.com": ["microsoft.com", "zoom.us", "discord.com", "google.com"]
    }

    async def find_similar_companies(self, domain: str) -> List[str]:
        logger.info(f"[Local Cache] Performing offline competitor lookup for {domain}...")
        clean_domain = domain.lower().strip()
        
        # Find match in mock registry
        for key, value in self.MOCK_COMPETITORS.items():
            if key in clean_domain:
                logger.info(f"[Local Cache] Found {len(value)} mock competitors in offline registry.")
                return value
                
        # Default fallback list of startups/competitors if domain is unknown
        default_competitors = ["vercel.com", "netlify.com", "heroku.com", "github.com", "gitlab.com"]
        logger.info(f"[Local Cache] Domain unknown. Returning generic fallback competitors.")
        return [d for d in default_competitors if d != clean_domain]


# Inline helper to prevent circular dependencies in imports
async def asyncio_gather_wrapper(tasks):
    import asyncio
    return await asyncio.gather(*tasks)
