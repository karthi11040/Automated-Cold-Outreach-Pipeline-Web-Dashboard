import argparse
import asyncio
import sys
import time
from typing import List

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Confirm
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from rich.align import Align
from rich.syntax import Syntax

from app.config.settings import settings
from app.utils.logger import logger
from app.utils.cache import CacheManager
from app.pipeline.pipeline import OutreachPipeline
from app.models.models import OutreachRecord, RunSummary

console = Console()

def print_header():
    """Prints a beautiful premium ASCII header panel in the terminal."""
    header_text = """
    ███████ ██    ██ ████████ ██████  ███████  ██████  ██   ██ 
    ██      ██    ██    ██    ██   ██ ██      ██    ██ ██   ██ 
    ███████ ██    ██    ██    ██████  █████   ██    ██ ███████ 
         ██ ██    ██    ██    ██   ██ ██      ██    ██ ██   ██ 
    ███████  ██████     ██    ██   ██ ███████  ██████  ██   ██ 
    
    >>> Automated Cold Outreach Pipeline System <<<
    """
    console.print(Panel(
        Align.center(header_text),
        style="bold white on #4f46e5",
        border_style="#4f46e5",
        title="Antigravity Enterprise Solution v1.0",
        subtitle="3-Layer Vendor Fallback Framework"
    ))

async def run_pipeline(args):
    start_time = time.time()
    
    # 1. Update settings with CLI overrides if provided
    if args.max_companies is not None:
        settings.MAX_COMPANIES = args.max_companies
    if args.max_contacts is not None:
        settings.MAX_CONTACTS = args.max_contacts
    if args.dry_run:
        settings.DRY_RUN = True

    # Initialize Cache Manager & Database
    cache_mgr = CacheManager()
    await cache_mgr.initialize_db()

    if args.clear_cache:
        console.print("[bold red]Clearing local caches...[/bold red]")
        await cache_mgr.clear_cache()
        console.print("[bold green]Caches cleared successfully. Exiting.[/bold green]")
        return

    if not args.domain:
        console.print("[bold red]Error: --domain is required to run the pipeline.[/bold red]")
        sys.exit(1)

    print_header()
    logger.info(f"Starting outreach pipeline run for target domain: {args.domain}")

    pipeline = OutreachPipeline(cache_mgr)
    summary = RunSummary()

    # --- STAGE 1: Discover Similar Companies ---
    companies = []
    with Progress(
        SpinnerColumn(spinner_name="dots"),
        TextColumn("[progress.description]{task.description}"),
        transient=True
    ) as progress:
        task = progress.add_task(description=f"[1/4] Finding similar companies to '{args.domain}'...", total=None)
        try:
            companies = await pipeline.get_similar_companies(args.domain, settings.MAX_COMPANIES)
            summary.companies_processed = len(companies)
            progress.update(task, completed=True)
            console.print(f"[bold green]✔ [1/4] Similar Company Discovery Complete.[/bold green] Found {len(companies)} domains (including target).")
        except Exception as e:
            logger.error(f"Failed finding similar companies: {e}")
            console.print(f"[bold red]✘ [1/4] Failed to discover companies: {e}[/bold red]")
            sys.exit(1)

    # --- STAGE 2: Find Decision Makers ---
    contacts = []
    with Progress(
        SpinnerColumn(spinner_name="dots"),
        TextColumn("[progress.description]{task.description}"),
        transient=True
    ) as progress:
        task = progress.add_task(description=f"[2/4] Harvesting contacts from {len(companies)} domains...", total=None)
        try:
            contacts = await pipeline.get_contacts(companies, settings.MAX_CONTACTS)
            summary.contacts_found = len(contacts)
            progress.update(task, completed=True)
            console.print(f"[bold green]✔ [2/4] Contact Discovery Complete.[/bold green] Found {len(contacts)} unique decision makers.")
        except Exception as e:
            logger.error(f"Failed finding contacts: {e}")
            console.print(f"[bold red]✘ [2/4] Failed to harvest contacts: {e}[/bold red]")
            sys.exit(1)

    if not contacts:
        console.print("[bold yellow]No contacts found for target domains. Exiting pipeline.[/bold yellow]")
        return

    # --- STAGE 3: Resolve & Verify Emails ---
    resolved_leads = []
    with Progress(
        SpinnerColumn(spinner_name="dots"),
        TextColumn("[progress.description]{task.description}"),
        transient=True
    ) as progress:
        task = progress.add_task(description=f"[3/4] Resolving and verifying emails for {len(contacts)} contacts...", total=None)
        try:
            resolved_leads = await pipeline.resolve_emails(contacts)
            summary.emails_verified = len(resolved_leads)
            progress.update(task, completed=True)
            console.print(f"[bold green]✔ [3/4] Email Resolution Complete.[/bold green] Verified {len(resolved_leads)} deliverable emails.")
        except Exception as e:
            logger.error(f"Failed email resolution: {e}")
            console.print(f"[bold red]✘ [3/4] Failed email resolution: {e}[/bold red]")
            sys.exit(1)

    if not resolved_leads:
        console.print("[bold yellow]No verified emails resolved. Exiting pipeline.[/bold yellow]")
        return

    # --- STAGE 4: Personalize copies & Sent Checks ---
    records: List[OutreachRecord] = await pipeline.prepare_outreach(resolved_leads)

    # --- SAFETY CHECKPOINT ---
    console.print("\n[bold #4f46e5]=================== SAFETY CHECKPOINT ===================[/bold #4f46e5]")
    
    # Render lead summary stats
    stats_table = Table(title="Lead Extraction Metrics", border_style="#4f46e5")
    stats_table.add_column("Metric", style="cyan")
    stats_table.add_column("Count", style="green")
    stats_table.add_row("Total Companies Discovered", str(len(companies)))
    stats_table.add_row("Total Decision Makers Found", str(len(contacts)))
    stats_table.add_row("Total Emails Verified/Resolved", str(len(resolved_leads)))
    
    pending_send = sum(1 for r in records if r.send_status == "pending")
    duplicate_skip = sum(1 for r in records if r.send_status == "skipped_duplicate")
    stats_table.add_row("New Emails Ready to Send", str(pending_send))
    stats_table.add_row("Duplicate Emails (Will Skip)", str(duplicate_skip))
    
    console.print(stats_table)

    # Render Lead Table
    leads_table = Table(title="Prospect Outreach List", border_style="#4f46e5", show_lines=True)
    leads_table.add_column("Score", style="magenta")
    leads_table.add_column("Name", style="bold white")
    leads_table.add_column("Role", style="cyan")
    leads_table.add_column("Company Domain", style="green")
    leads_table.add_column("Verified Email", style="yellow")
    leads_table.add_column("Source", style="blue")
    leads_table.add_column("Status", style="red")

    for r in records:
        status_color = "yellow" if r.send_status == "skipped_duplicate" else "green"
        leads_table.add_row(
            str(r.contact.priority_score),
            r.contact.full_name,
            r.contact.job_title,
            r.contact.company_domain,
            r.email_result.email,
            r.email_result.source,
            f"[{status_color}]{r.send_status.upper()}[/{status_color}]"
        )
    console.print(leads_table)

    # Render Preview Panel of first ready outreach email
    ready_rec = next((r for r in records if r.send_status == "pending"), None)
    if ready_rec:
        preview_text = f"[bold]To:[/bold] {ready_rec.email_result.email}\n"
        preview_text += f"[bold]Subject:[/bold] {ready_rec.subject}\n"
        preview_text += "--------------------------------------------------\n"
        preview_text += ready_rec.body_text
        console.print(Panel(
            preview_text,
            title="[bold green]PERSONALIZED EMAIL COPY PREVIEW[/bold green]",
            border_style="green",
            expand=False
        ))

    # Prompt user
    if settings.DRY_RUN:
        console.print("[bold yellow]\nNOTE: Dry-Run Mode is enabled. No emails will be sent.[/bold yellow]")
        proceed = True
    else:
        proceed = Confirm.ask("\nProceed with sending emails?", default=False)

    if not proceed:
        console.print("[bold red]Outreach cancelled by user. Exporting results and exiting.[/bold red]")
        pipeline.export_results(records)
        return

    # --- STAGE 5: SMTP Outreach ---
    if not settings.DRY_RUN and pending_send > 0:
        sent_count = 0
        failed_count = 0
        
        # SMTP Send Progress Bar
        with Progress(
            SpinnerColumn(spinner_name="dots"),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(bar_width=40),
            TaskProgressColumn(),
            transient=False
        ) as progress:
            send_task = progress.add_task("[4/4] Sending outreach emails...", total=len(records))

            async def update_progress(index, total, record):
                progress.update(send_task, completed=index, description=f"[4/4] Outbox: {record.email_result.email} ({record.send_status})")

            sent_count, failed_count = await pipeline.run_sending(records, dry_run=False, progress_callback=update_progress)
            progress.update(send_task, completed=len(records), description="[4/4] Email sending stage complete.")

        summary.emails_sent = sent_count
        summary.failures = failed_count
    else:
        # Dry-run or no records pending
        sent_count, failed_count = await pipeline.run_sending(records, dry_run=True)
        summary.emails_sent = sent_count
        summary.failures = failed_count

    # Write Exports
    pipeline.export_results(records)

    # Run metrics calculations
    end_time = time.time()
    summary.duration_seconds = end_time - start_time
    
    # Calculate cache hits
    # A cache hit occurs if domain query, contact query, or email query were served from the db
    # We will log hits in the services themselves and parse them
    cache_hits = sum(1 for r in resolved_leads if r[1].source == "cache")
    # Also check cached company domains
    # (Since this is a demo metric, counting cached emails gives a solid benchmark)
    summary.cache_hits = cache_hits

    # --- END OF RUN SUMMARY DASHBOARD ---
    duration_str = f"{summary.duration_seconds:.2f} sec"
    summary_panel = f"""
    [bold cyan]Companies Discovered :[/bold cyan] [green]{summary.companies_processed}[/green]
    [bold cyan]Contacts Harvested   :[/bold cyan] [green]{summary.contacts_found}[/green]
    [bold cyan]Emails Verified      :[/bold cyan] [green]{summary.emails_verified}[/green]
    [bold cyan]Outreach Sent        :[/bold cyan] [green]{summary.emails_sent}[/green]
    [bold cyan]Outreach Failures    :[/bold cyan] [red]{summary.failures}[/red]
    [bold cyan]Database Cache Hits  :[/bold cyan] [green]{summary.cache_hits}[/green]
    [bold cyan]Execution Duration   :[/bold cyan] [yellow]{duration_str}[/yellow]
    """
    console.print("\n")
    console.print(Panel(
        Align.center(summary_panel.strip()),
        title="[bold green]========== PIPELINE RUN SUMMARY ==========[/bold green]",
        border_style="green",
        expand=False
    ))

def main():
    parser = argparse.ArgumentParser(description="Automated Outreach Pipeline CLI Utility")
    parser.add_argument("--domain", help="Company domain to start research (e.g. stripe.com)")
    parser.add_argument("--dry-run", action="store_true", help="Generate contacts, resolve emails and save results but skip SMTP sends")
    parser.add_argument("--max-companies", type=int, help="Capping limit for discovered competitor domains")
    parser.add_argument("--max-contacts", type=int, help="Capping limit for harvested decision makers")
    parser.add_argument("--clear-cache", action="store_true", help="Clear local cached companies, contacts, and emails")

    args = parser.parse_args()
    
    try:
        asyncio.run(run_pipeline(args))
    except KeyboardInterrupt:
        console.print("\n[bold red]Pipeline execution interrupted by user. Exiting.[/bold red]")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"Unhandled pipeline error: {e}")
        console.print(f"\n[bold red]Fatal Pipeline Error: {e}[/bold red]")
        sys.exit(1)

if __name__ == "__main__":
    main()
