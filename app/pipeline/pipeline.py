import os
import csv
import json
import time
import asyncio
from typing import List, Dict, Tuple, Optional
from jinja2 import Template
import httpx

from app.config.settings import settings
from app.models.models import Contact, EmailResult, OutreachRecord, RunSummary
from app.utils.logger import logger
from app.utils.cache import CacheManager
from app.services.serp_service import OceanIoService, SerpService, LocalCompanyService
from app.services.apollo_service import ProspeoService, ApolloService, MockContactProvider
from app.services.snov_service import EazyreachService, SnovService, EmailPatternGenerator
from app.services.email_service import get_email_provider

class OutreachPipeline:
    def __init__(self, cache_manager: CacheManager):
        self.cache = cache_manager
        
        # 1. Company Discovery strategies
        self.ocean_io = OceanIoService()
        self.serp_api = SerpService()
        self.local_comp = LocalCompanyService()
        
        # 2. Contact discovery strategies
        self.prospeo = ProspeoService()
        self.apollo = ApolloService()
        self.mock_contacts = MockContactProvider()
        
        # 3. Email discovery strategies
        self.eazyreach = EazyreachService()
        self.snov = SnovService()
        self.pattern_gen = EmailPatternGenerator()

    def _infer_industry(self, domain: str) -> str:
        """Infers a professional market category based on company domain."""
        domain_lower = domain.lower()
        if any(kw in domain_lower for kw in ["openai", "anthropic", "cohere", "mistral", "deepmind", "ai", "brain"]):
            return "Artificial Intelligence & LLMs"
        if any(kw in domain_lower for kw in ["stripe", "paypal", "adyen", "checkout", "finance", "bank", "pay"]):
            return "Financial Technology (FinTech)"
        if any(kw in domain_lower for kw in ["slack", "zoom", "teams", "discord", "meet"]):
            return "Collaboration Software (SaaS)"
        if any(kw in domain_lower for kw in ["github", "gitlab", "vercel", "netlify", "aws", "cloud", "dev"]):
            return "Developer Tools & Cloud Infrastructure"
        return "Technology & Software Services"

    def _clean_company_name(self, domain: str) -> str:
        """Cleans domain into a presentable brand name."""
        parts = domain.split(".")
        if len(parts) > 1:
            if parts[0] in ("www", "blog", "app", "mail"):
                name = parts[1]
            else:
                name = parts[0]
            return name.capitalize()
        return domain.capitalize()

    # --- STAGE 1: Discover Similar Companies ---
    async def get_similar_companies(self, target_domain: str, max_companies: int) -> List[str]:
        # Check cache first
        cached = await self.cache.get_cached_companies(target_domain)
        if cached is not None:
            logger.info(f"[Pipeline] Found cached similar companies for {target_domain}")
            # Add target domain itself
            combined = [target_domain] + cached
            return list(dict.fromkeys(combined))[:max_companies + 1]

        similar_domains = []
        # Attempt Level 1 (Ocean.io)
        try:
            similar_domains = await self.ocean_io.find_similar_companies(target_domain)
        except Exception:
            # Attempt Level 2 (SerpAPI)
            try:
                similar_domains = await self.serp_api.find_similar_companies(target_domain)
            except Exception:
                # Level 3 Fallback
                similar_domains = await self.local_comp.find_similar_companies(target_domain)

        # Cache discoveries
        await self.cache.set_cached_companies(target_domain, similar_domains)
        
        # Combine target domain with similar domains
        combined = [target_domain] + similar_domains
        # Deduplicate and cap
        deduped = list(dict.fromkeys(combined))
        return deduped[:max_companies + 1]

    # --- STAGE 2: Find Decision Makers Concurrently ---
    async def _fetch_contacts_for_domain(self, domain: str, sem: asyncio.Semaphore) -> List[Contact]:
        async with sem:
            # Check cache first
            cached = await self.cache.get_cached_contacts(domain)
            if cached is not None:
                return cached

            contacts = []
            # Level 1 Strategy (Prospeo)
            try:
                contacts = await self.prospeo.find_decision_makers(domain)
            except Exception:
                # Level 2 Strategy (Apollo)
                try:
                    contacts = await self.apollo.find_decision_makers(domain)
                except Exception:
                    # Level 3 Fallback (Mock)
                    contacts = await self.mock_contacts.find_decision_makers(domain)

            # Cache results
            await self.cache.set_cached_contacts(domain, contacts)
            return contacts

    async def get_contacts(self, domains: List[str], max_contacts: int) -> List[Contact]:
        logger.info(f"[Pipeline] Fetching contacts concurrently for {len(domains)} domains...")
        sem = asyncio.Semaphore(3)  # Concurrency limit
        tasks = [self._fetch_contacts_for_domain(d, sem) for d in domains]
        
        # Wait for all domains to complete, ignoring errors in individual domains
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        all_contacts: List[Contact] = []
        for res in results:
            if isinstance(res, Exception):
                logger.error(f"[Pipeline] Error fetching contacts for a domain: {res}")
            elif isinstance(res, list):
                all_contacts.extend(res)

        # Deduplicate contacts by full name + domain
        seen_contacts = set()
        unique_contacts = []
        for c in all_contacts:
            contact_key = f"{c.full_name.lower()}:{c.company_domain.lower()}"
            if contact_key not in seen_contacts:
                seen_contacts.add(contact_key)
                unique_contacts.append(c)

        # Sort by title priority score descending
        unique_contacts.sort(key=lambda x: x.priority_score, reverse=True)
        logger.info(f"[Pipeline] Found and prioritised {len(unique_contacts)} unique contacts.")
        
        # Cap to max contacts limit
        return unique_contacts[:max_contacts]

    # --- STAGE 3: Resolve & Verify Emails Concurrently ---
    async def _resolve_email_for_contact(self, contact: Contact, sem: asyncio.Semaphore) -> Tuple[Contact, Optional[EmailResult]]:
        async with sem:
            # Check cache first
            cached = await self.cache.get_cached_email(contact.first_name, contact.last_name, contact.company_domain)
            if cached:
                # Map cached status
                cached.source = "cache"
                return contact, cached

            # Level 1 Strategy (Eazyreach)
            try:
                result = await self.eazyreach.find_and_verify_email(contact)
                if result:
                    await self.cache.set_cached_email(contact.first_name, contact.last_name, contact.company_domain, result)
                    return contact, result
            except Exception:
                pass

            # Level 2 Strategy (Snov.io)
            try:
                result = await self.snov.find_and_verify_email(contact)
                if result:
                    await self.cache.set_cached_email(contact.first_name, contact.last_name, contact.company_domain, result)
                    return contact, result
            except Exception:
                pass

            # Level 3 Fallback Strategy (Local pattern generator)
            result = await self.pattern_gen.find_and_verify_email(contact)
            if result:
                await self.cache.set_cached_email(contact.first_name, contact.last_name, contact.company_domain, result)
            return contact, result

    async def resolve_emails(self, contacts: List[Contact]) -> List[Tuple[Contact, EmailResult]]:
        logger.info(f"[Pipeline] Resolving and verifying emails concurrently for {len(contacts)} contacts...")
        sem = asyncio.Semaphore(5)  # Concurrency limit
        tasks = [self._resolve_email_for_contact(c, sem) for c in contacts]
        
        results = await asyncio.gather(*tasks)
        
        resolved = []
        for contact, email_res in results:
            if email_res:
                # Filter out explicit invalid emails
                if email_res.status == "invalid":
                    logger.warning(f"[Pipeline] Skipping contact {contact.full_name} due to verified INVALID email status.")
                    continue
                resolved.append((contact, email_res))
                
        return resolved

    async def _generate_ai_personalization(self, contact: Contact, company_name: str, industry: str) -> Optional[Tuple[str, str]]:
        """Queries OpenRouter to generate highly personalized subject and email body."""
        if not settings.OPENROUTER_API_KEY:
            return None

        url = "https://openrouter.ai/api/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.OPENROUTER_API_KEY}",
            "HTTP-Referer": "http://localhost:3000",
            "X-Title": "Outreach Pipeline",
            "Content-Type": "application/json"
        }
        
        system_prompt = (
            "You are a professional B2B copywriter. Respond ONLY with a valid JSON object containing two keys: "
            "'subject' (a catchy, direct subject line) and 'body' (the personalized cold email body, about 3-4 sentences). "
            "Do not output any markdown formatting, surrounding text, or backticks, just the raw JSON object."
        )
        user_prompt = (
            f"Write a short, highly personalized cold email to:\n"
            f"Name: {contact.first_name} {contact.last_name}\n"
            f"Role: {contact.job_title}\n"
            f"Company: {company_name}\n"
            f"Industry: {industry}\n\n"
            f"Make sure to reference their role and company name, keep the tone professional yet casual, "
            f"explain how we help teams optimize workflows, and include a clear, low-friction call-to-action. "
            f"Do not include any placeholders (like [Your Name])."
        )
        
        payload = {
            "model": settings.OPENROUTER_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "response_format": {"type": "json_object"}
        }

        try:
            async with httpx.AsyncClient(timeout=settings.API_TIMEOUT) as client:
                response = await client.post(url, json=payload, headers=headers)
                response.raise_for_status()
                result = response.json()
                
                content = result["choices"][0]["message"]["content"]
                # Clean up markdown block wraps if model output contains them despite prompt instructions
                content_clean = content.strip()
                if content_clean.startswith("```"):
                    lines = content_clean.split("\n")
                    if lines[0].startswith("```json"):
                        content_clean = "\n".join(lines[1:-1])
                    else:
                        content_clean = "\n".join(lines[1:-1])
                
                data = json.loads(content_clean)
                subject = data.get("subject")
                body = data.get("body")
                if subject and body:
                    return subject, body
        except Exception as e:
            logger.error(f"[OpenRouter] Failed to generate AI copy: {e}. Falling back to Jinja2 template.")
        return None

    # --- STAGE 4: Personalize Copy and Build Records ---
    async def prepare_outreach(self, resolved_leads: List[Tuple[Contact, EmailResult]]) -> List[OutreachRecord]:
        logger.info("[Pipeline] Personalising email copies and building pipeline records...")
        
        # Load templates
        txt_path = os.path.join("data", "templates", "cold_outreach.txt")
        html_path = os.path.join("data", "templates", "cold_outreach.html")
        
        with open(txt_path, "r", encoding="utf-8") as f:
            txt_template_content = f.read()
            
        with open(html_path, "r", encoding="utf-8") as f:
            html_template_content = f.read()

        # Parse subject from txt template
        subject_line = "Partnership Query for {{company}}"
        body_text_template = txt_template_content
        if txt_template_content.startswith("Subject:"):
            lines = txt_template_content.split("\n")
            subject_line = lines[0].replace("Subject:", "").strip()
            body_text_template = "\n".join(lines[1:]).strip()

        records = []
        for contact, email_res in resolved_leads:
            company_name = self._clean_company_name(contact.company_domain)
            industry = self._infer_industry(contact.company_domain)

            # AI-generated copy or template-based fallback
            subject = None
            body_text = None

            if settings.OPENROUTER_API_KEY:
                ai_res = await self._generate_ai_personalization(contact, company_name, industry)
                if ai_res:
                    subject, body_text = ai_res
                    logger.info(f"[Pipeline] Successfully generated AI personalization via OpenRouter for {contact.full_name}")

            if not subject or not body_text:
                jinja_context = {
                    "name": contact.first_name,
                    "company": company_name,
                    "role": contact.job_title,
                    "industry": industry
                }
                subject = Template(subject_line).render(jinja_context)
                body_text = Template(body_text_template).render(jinja_context)
                logger.debug(f"[Pipeline] Generated template-based personalization for {contact.full_name}")

            # Format body text for HTML render
            body_html_formatted = body_text.replace("\n", "<br>")
            
            # Render HTML template using Jinja2
            html_context = {
                "name": contact.first_name,
                "company": company_name,
                "role": contact.job_title,
                "industry": industry,
                "body": body_html_formatted
            }
            body_html = Template(html_template_content).render(html_context)

            # Check sent history (UNIQUE constraint protection)
            is_dup = await self.cache.is_email_already_sent(email_res.email)
            send_status = "skipped_duplicate" if is_dup else "pending"

            records.append(OutreachRecord(
                contact=contact,
                email_result=email_res,
                subject=subject,
                body_text=body_text,
                body_html=body_html,
                send_status=send_status
            ))

        return records

    # --- STAGE 5: Execute Outreach Sending ---
    async def run_sending(self, records: List[OutreachRecord], dry_run: bool, progress_callback=None) -> Tuple[int, int]:
        sent_count = 0
        failed_count = 0
        
        # Resolve active email provider strategy
        email_provider = get_email_provider("mock" if dry_run else settings.EMAIL_PROVIDER)

        for i, rec in enumerate(records):
            if progress_callback:
                await progress_callback(i, len(records), rec)

            if rec.send_status == "skipped_duplicate":
                logger.info(f"[Pipeline] Bypassed sent recipient: {rec.email_result.email}")
                continue

            if dry_run:
                rec.send_status = "skipped_dry_run"
                sent_count += 1
                # Still log in database sent history for testing if mock but skip in prod
                continue

            try:
                # Strict sequential delay to prevent spam classifications
                if sent_count > 0 or failed_count > 0:
                    await asyncio.sleep(settings.SMTP_SEND_DELAY)

                success = await email_provider.send_email(
                    recipient=rec.email_result.email,
                    subject=rec.subject,
                    body_text=rec.body_text,
                    body_html=rec.body_html
                )

                if success:
                    rec.send_status = "sent"
                    sent_count += 1
                    # Log in permanent sent history database
                    await self.cache.log_sent_email(rec.email_result.email, rec.contact.company_domain, rec.subject, "sent")
                else:
                    rec.send_status = "failed"
                    rec.error_message = "SMTP delivery reports failure"
                    failed_count += 1
                    await self.cache.log_sent_email(rec.email_result.email, rec.contact.company_domain, rec.subject, "failed")

            except Exception as e:
                rec.send_status = "failed"
                rec.error_message = str(e)
                failed_count += 1
                logger.error(f"[Pipeline] SMTP Error sending to {rec.email_result.email}: {e}")
                # Log failed attempt in database
                await self.cache.log_sent_email(rec.email_result.email, rec.contact.company_domain, rec.subject, "failed")

        return sent_count, failed_count

    # --- STAGE 6: Double Export CSV + JSON ---
    def export_results(self, records: List[OutreachRecord], task_id: Optional[str] = None):
        export_dir = "data"
        os.makedirs(export_dir, exist_ok=True)
        
        csv_paths = [os.path.join(export_dir, "outreach_results.csv")]
        json_paths = [os.path.join(export_dir, "outreach_results.json")]
        
        if task_id:
            csv_paths.append(os.path.join(export_dir, f"outreach_results_{task_id}.csv"))
            json_paths.append(os.path.join(export_dir, f"outreach_results_{task_id}.json"))

        logger.info(f"[Pipeline] Exporting records to CSV ({csv_paths}) and JSON ({json_paths})...")

        # 1. CSV Export
        for csv_path in csv_paths:
            try:
                with open(csv_path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerow(["company", "person_name", "role", "linkedin_url", "email", "status", "priority_score"])
                    for r in records:
                        writer.writerow([
                            r.contact.company_domain,
                            r.contact.full_name,
                            r.contact.job_title,
                            r.contact.linkedin_url or "",
                            r.email_result.email,
                            r.send_status,
                            r.contact.priority_score
                        ])
            except Exception as e:
                logger.error(f"Error writing CSV export to {csv_path}: {e}")

        # 2. JSON Export
        serializable_records = []
        for r in records:
            serializable_records.append({
                "contact": r.contact.model_dump(),
                "email": r.email_result.model_dump(),
                "outreach": {
                    "subject": r.subject,
                    "status": r.send_status,
                    "error": r.error_message
                }
            })
            
        for json_path in json_paths:
            try:
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(serializable_records, f, indent=2)
            except Exception as e:
                logger.error(f"Error writing JSON export to {json_path}: {e}")
