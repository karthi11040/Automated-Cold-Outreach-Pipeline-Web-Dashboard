# Architectural Design Decisions - Automated Outreach Pipeline

This document outlines the core engineering decisions, design patterns, and tradeoffs selected for the Automated Outreach Pipeline. It is structured to help you navigate technical walk-throughs in engineering interviews.

---

## 1. Multi-Layer Resilient Fallback Architecture

### The Design Goal
Outreach APIs are volatile: endpoints get rate-limited, keys expire, and databases can return blank search profiles. We implemented a **3-Layer Fallback Strategy** across every external boundary.

### How it Works
1. **Level 1 (Primary - Enterprise API):** We target top-tier specialized search systems (Ocean.io for competitor lookups, Prospeo for contact finding, Eazyreach for email discovery, Brevo for SMTP delivery).
2. **Level 2 (Secondary - Fallback API):** If Level 1 credentials are missing or return a status error (e.g. 401 Unauthorized, 429 Rate Limit), the system seamlessly delegates to secondary providers (SerpAPI search parsing, Apollo.io API, Snov.io verification, Gmail SMTP).
3. **Level 3 (Tertiary - Offline/Mock Generator):** If Level 2 APIs also fail or lack keys, the pipeline falls back to an offline rule-based local generator (e.g., extracting competitors from a mock list, simulating decision-maker details, generating corporate email patterns, mock logging email outbox).

### Why this design?
- **Zero-Crash Guarantees:** Ensures a live demo will never freeze or fail due to network, auth, or credit issues.
- **Interchangeability:** External integrations are isolated. You can easily insert new vendors by creating a subclass of the service interfaces without modifying the core pipeline orchestrator.

---

## 2. SQLite local Caching and Sent History

We used local **SQLite** via the `aiosqlite` asynchronous driver to store query responses and sent history.

### Tradeoffs & Decisions
- **Embedded Database:** SQLite has zero external process overhead (unlike Redis or PostgreSQL). It compiles to a single database file, making it highly portable for developer environments.
- **Why Caching?** API queries cost money (credits). Caching results prevents redundant lookups and speeds up subsequent runs.
- **Dynamic TTLs (Time-To-Live):**
  - **Company Lookalikes (30 Days):** Company profiles and competitors change slowly, so lookalikes remain valid for a month.
  - **Contacts (14 Days):** Decision makers change roles or companies more frequently.
  - **Emails (7 Days):** Email address verification is highly time-sensitive; stale verification leads to hard bounces.
- **UNIQUE constraint on outreach history:** We enforced a `UNIQUE(email)` index at the database schema level. Even if the orchestrator fails to deduplicate contacts in memory, the database acts as a final barrier to prevent sending duplicate outreach to the same recipient, protecting brand reputation.

---

## 3. Concurrency via Asyncio & Semaphores

API integrations are highly **I/O-bound**. Waiting for sequential HTTP calls over multiple competitor domains and contacts would create a significant bottleneck.

- **Concurreny with `asyncio.gather`:** We execute search processes in parallel.
- **Rate-Limit Semaphores:** To prevent overwhelming external endpoints (which leads to 429 rate limit classifications), we throttle concurrent requests using `asyncio.Semaphore`. We cap contact lookup to `3` concurrent queries and email lookup to `5` concurrent queries.
- **Throttling Send Queue:** To avoid Gmail and Brevo spam classification blocks, email sends are dispatched sequentially with a strict `1.5` second cooling delay between SMTP logins.

---

## 4. Vendor Comparisons: "Why not X?"

When asked by interviewers why specific technologies were preferred over others, use these comparisons:

### 1. Snov.io vs. Hunter.io
- **Hunter.io** has a great API but primarily infers emails based on domain-wide patterns, which leads to high bounce rates on newer or small domains.
- **Snov.io** provides a direct name-to-email query endpoint with individual verification logs, making it more reliable for specific contact lookups.

### 2. Apollo.io vs. Prospeo
- **Prospeo** is specialized in scraping and parsing real-time LinkedIn profiles, making its data fresher.
- **Apollo.io** has a larger static database with rich organization attributes (e.g. employee size, revenue), making it easier to filter by corporate hierarchy at scale.

### 3. SerpAPI vs. Ocean.io
- **Ocean.io** is a powerful enterprise tool for company lookalikes, but it requires a premium subscription and has restricted access.
- **SerpAPI** allows querying organic Google searches directly. Running queries for `Competitors` and `Alternatives` extracts user-generated recommendation lists, directories, and blog posts, which often contain fresh market signals.

### 4. Gmail SMTP vs. Brevo API
- **Brevo** is a transactional email service designed for bulk delivery, providing stats like open rates and bounce logs.
- **Gmail SMTP** is optimized for personal, high-touch, direct one-to-one messaging, but it has strict daily sending caps (500/day for free accounts). We abstract both behind a unified `BaseEmailService` interface to support either scale.
