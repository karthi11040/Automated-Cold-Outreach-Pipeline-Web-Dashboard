# 🚀 Automated Cold Outreach Pipeline & Web Dashboard

[![Python](https://img.shields.io/badge/Python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![Django](https://img.shields.io/badge/Django-4.2+-092e20?style=flat&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-3.0+-38bdf8?style=flat&logo=tailwind-css&logoColor=white)](https://tailwindcss.com/)
[![SQLite](https://img.shields.io/badge/SQLite-3.0+-003b57?style=flat&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Pytest](https://img.shields.io/badge/Pytest-7.0+-0a9edc?style=flat&logo=pytest&logoColor=white)](https://docs.pytest.org/)

A production-quality, asynchronous, highly resilient cold outreach pipeline. The system automates competitor discovery, decision-maker harvesting, work email verification, and personalized outreach copy generation, featuring a **3-Layer Resilient Fallback Architecture** and a dynamic **glassmorphism Web Dashboard** built with Django.

---

## 🗺️ 1. System Architecture

### Request Lifecycle Flow
```mermaid
graph TD
    Domain[Target Domain input e.g. stripe.com] --> Stage1[Stage 1: Company Discovery]
    Stage1 --> Stage2[Stage 2: Contact Discovery]
    Stage2 --> Stage3[Stage 3: Email Resolution]
    Stage3 --> Stage4[Stage 4: Personalization Engine]
    Stage4 --> Checkpoint{Outbox Safety Checkpoint}
    Checkpoint -- Approved --> Stage5[Stage 5: Email Dispatch]
    Checkpoint -- Cancelled --> End([Stop])
    Stage5 --> Completed([Completed])
```

### 3-Layer Resilient Fallback Stack
The pipeline operates on a fallback model: if a primary (Level 1) enterprise provider credentials block is encountered or returns failures, it transparently degrades to secondary API limits, then to local mock generators, ensuring **zero-crash execution**.

| Stage | Level 1 (Enterprise) | Level 2 (Secondary APIs) | Level 3 (Offline Local Fallback) |
| :--- | :--- | :--- | :--- |
| **1. Company Discovery** | `Ocean.io` API | `SerpAPI` (Competitor Searches) | Local Lookalike Directory Registry |
| **2. Contact Harvesting** | `Prospeo` API | `Apollo.io` API | Target Domain Mock Contact Generator |
| **3. Email Verification** | `Eazyreach` API | `Snov.io` API | Deterministic Pattern Guessing Engine |
| **4. Email Dispatch** | `Brevo` SMTP / API | `Gmail` SMTP Client | Local Outbox JSON/CSV Logger |

---

## ✨ 2. Key Features

- **🛡️ 3-Layer Fallbacks:** Built-in resilience where missing API keys or provider outages trigger automated backups, guaranteeing success.
- **⚡ Async Concurrency:** Parallel requests via `asyncio.gather` throttled by semaphores (`asyncio.Semaphore(3)`) to prevent rate limits.
- **💾 Local SQLite Caching:** Caching database with customized Time-to-Live settings (30 days for companies, 14 days for contacts, 7 days for emails) to minimize API cost.
- **🔬 Safety Checkpoint & Preview:** Console tables and UI frames display contact validity, priority scores, and a full personalized HTML email copy preview before triggering SMTP.
- **🕒 12-Hour Local Timestamps:** All searches and email history runs are logged persistently inside SQLite using the local system time formatted to 12-hour AM/PM.
- **📊 Double Export:** Automatically saves results to both `data/outreach_results_{task_id}.json` and `data/outreach_results_{task_id}.csv` to prevent overriding past campaign runs.

---

## 🔌 3. Integration Stack & Tools Used

The pipeline relies on a collection of industry-standard APIs and services to discover, harvest, verify, and message target contacts:

- **Company Discovery (Stage 1):**
  - [Ocean.io](https://www.ocean.io/) (Level 1 Enterprise) — Used for advanced lookalike company searches and firmographics search matching.
  - [SerpAPI](https://serpapi.com/) (Level 2 Secondary) — Performs search engine scraping (e.g. Google Search queries) to locate business competitors.
- **Contact Harvesting (Stage 2):**
  - [Prospeo](https://prospeo.io/) (Level 1 Enterprise) — Enterprise-grade contact data harvester for finding target personnel.
  - [Apollo.io](https://apollo.io/) (Level 2 Secondary) — High-coverage database for scraping professional contacts and executive directories.
- **Email Resolution & Verification (Stage 3):**
  - [Eazyreach](https://eazyreach.com/) (Level 1 Enterprise) — Enterprise platform to guess and verify work emails.
  - [Snov.io](https://snov.io/) (Level 2 Secondary) — API used to verify domain emails and ensure high deliverability/low bounce rates.
- **Copywriting & AI Personalization (Stage 4):**
  - [OpenRouter](https://openrouter.ai/) (Gemini 2.5 Flash) — Orchestrates dynamic email copy generation based on company profile, competitor context, and target persona.
- **Email Outreach Dispatch (Stage 5):**
  - [Brevo](https://www.brevo.com/) (Level 1 Enterprise) — Transactional email service provider utilized for scalable cold sends.
  - [Gmail SMTP](https://support.google.com/a/answer/176600) (Level 2 Secondary) — Fallback individual account mail dispatcher.

---

## 🛠️ 4. Quick Start & Setup

### Prerequisites
- Python 3.11+
- Virtualenv package manager

### Installation
1. Clone the repository and navigate into the workspace directory:
   ```bash
   cd subspace
   ```
2. Initialize and activate a virtual environment:
   ```bash
   python -m venv venv
   # On Windows:
   venv\Scripts\activate
   # On macOS/Linux:
   source venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

### Environment Configuration
1. Copy the environment configuration template:
   ```bash
   cp .env.example .env
   ```
2. Open `.env` and fill in your API credentials. 

> [!IMPORTANT]
> The pipeline will automatically fallback to Level 3 (offline mock mode) for any API whose key is omitted. You can test the application instantly without creating accounts!

---

## 🖥️ 5. Running via CLI

### 1. Run a Safe Demo (Dry Run Mode)
Discovers similar companies, harvests decision-makers, resolves work emails, caches results, and previews the outbox table without sending emails:
```bash
python main.py --domain openai.com --dry-run
```

### 2. Run with Capping Limits
Limits company lookups to 3 and contacts to 10 to conserve API credits:
```bash
python main.py --domain stripe.com --dry-run --max-companies 3 --max-contacts 10
```

### 3. Run Production Campaign (Live Sends)
Runs the live pipeline, showing a confirmation prompt `Proceed with sending emails? (Y/N)` before firing outreach SMTP:
```bash
python main.py --domain slack.com
```

### 4. Clear Local Database Cache
Purges company, contact, and email caches:
```bash
python main.py --clear-cache
```

---

## 🎨 6. Web Dashboard (Django Frontend)

We have built a premium, responsive glassmorphism dark-mode web dashboard under `web_dashboard/` to manage your campaign pipelines interactively.

### Dashboard Features
- **Real-Time Progress Tracking:** Watch visual progress indicators for company searches (25%), contact harvesting (50%), email verification (75%), and SMTP outbox sending (100%).
- **Interactive Checkpoint:** Inspect prospect profiles, priority scores, and review/edit personalized email copy inside a styled preview frame.
- **Tabbed Activity Log:**
  - **Search Run History:** Lists previous runs, domain targets, dates (stored in local 12-hour AM/PM format), and campaign status. Includes action links to **View** progress pages or download run datasets.
  - **Outbox Recipient History:** Log of individual recipient emails sent.
- **Dynamic Task Downloads:** Download the exact search run results anytime without overwriting previous campaigns.

### Launching the Dashboard
1. Activate your virtual environment and execute:
   ```bash
   python web_dashboard/manage.py runserver
   ```
2. Open your browser and navigate to `http://127.0.0.1:8000/`.

---

## 🧪 7. Automated Testing

We use `pytest` for unit and integration testing:
```bash
pytest -v
```

The test suite covers **21 tests** validating:
- **Fallback Logic:** Verifies fallback flows (Level 1 → Level 2 → Level 3) on API failures.
- **Concurrency & Semaphores:** Ensures requests are throttled correctly under high load.
- **Dynamic Caching:** Time-to-Live calculations and database constraint validations.
- **Django Views:** Routing, status polling, session restoration from SQLite cache, and JSON downloads.

---

## 📄 8. Documentation & Architecture

For a deep dive into the engineering choices, trade-offs, database schemas, and comparison comparisons (e.g. Snov.io vs Hunter.io), refer to the detailed [design-decisions.md](docs/design-decisions.md) document.

<div align="center">

**Built with ❤️ by [![@karthi11040](https://img.shields.io/badge/@karthi11040-100000?style=flat&logo=github&logoColor=white)](https://github.com/karthi11040)** 
</div>