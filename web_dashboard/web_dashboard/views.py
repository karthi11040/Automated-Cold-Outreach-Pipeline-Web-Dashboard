import uuid
import threading
import asyncio
import time
import os
import sqlite3
import json
from typing import Dict, Any
from django.shortcuts import render
from django.http import JsonResponse, HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt

from app.config.settings import settings
from app.utils.cache import CacheManager
from app.pipeline.pipeline import OutreachPipeline
from app.utils.logger import logger

# In-memory registry of running tasks
# Keys: task_id (str), Values: dict of progress state
PIPELINE_TASKS: Dict[str, Any] = {}
tasks_lock = threading.Lock()

# Helper background worker thread logic
def run_pipeline_worker(task_id: str, domain: str, max_companies: int, max_contacts: int, dry_run: bool):
    """Spawns a new event loop and runs the async pipeline orchestrator."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(
            run_pipeline_logic(task_id, domain, max_companies, max_contacts, dry_run)
        )
    finally:
        loop.close()

async def run_pipeline_logic(task_id: str, domain: str, max_companies: int, max_contacts: int, dry_run: bool):
    # Initialize cache and pipeline classes
    cache_mgr = CacheManager()
    await cache_mgr.initialize_db()
    
    # Log initial search run to persistent DB
    await cache_mgr.log_search_run(task_id, domain, max_companies, max_contacts, dry_run)
    
    pipeline = OutreachPipeline(cache_mgr)
    start_time = time.time()
    
    try:
        # 1. Company discovery
        with tasks_lock:
            PIPELINE_TASKS[task_id].update({
                "step": "Discovering similar companies (Stage 1/4)",
                "progress": 20
            })
        await cache_mgr.update_search_run_status(task_id, "running")
            
        companies = await pipeline.get_similar_companies(domain, max_companies)
        
        # 2. Contact harvesting
        with tasks_lock:
            PIPELINE_TASKS[task_id].update({
                "step": f"Harvesting contacts from {len(companies)} domains (Stage 2/4)",
                "progress": 40,
                "companies_found": len(companies)
            })
        await cache_mgr.update_search_run_status(task_id, "running", companies_found=len(companies))
            
        contacts = await pipeline.get_contacts(companies, max_contacts)
        
        # 3. Email resolution
        with tasks_lock:
            PIPELINE_TASKS[task_id].update({
                "step": f"Resolving and verifying emails for {len(contacts)} contacts (Stage 3/4)",
                "progress": 65,
                "contacts_found": len(contacts)
            })
        await cache_mgr.update_search_run_status(task_id, "running", contacts_found=len(contacts))
            
        resolved_leads = await pipeline.resolve_emails(contacts)
        
        # 4. Personalize template rendering
        with tasks_lock:
            PIPELINE_TASKS[task_id].update({
                "step": "Generating personalized copy templates",
                "progress": 80,
                "emails_verified": len(resolved_leads)
            })
        cache_hits = sum(1 for r in resolved_leads if r[1].source == "cache")
        await cache_mgr.update_search_run_status(task_id, "running", emails_verified=len(resolved_leads), cache_hits=cache_hits)
            
        records = await pipeline.prepare_outreach(resolved_leads)
        
        # Serialize records for rendering in checkpoint preview
        serialized_records = []
        for r in records:
            serialized_records.append({
                "name": r.contact.full_name,
                "role": r.contact.job_title,
                "domain": r.contact.company_domain,
                "score": r.contact.priority_score,
                "email": r.email_result.email,
                "source": r.email_result.source,
                "status": r.send_status,
                "subject": r.subject,
                "body": r.body_text
            })
            
        with tasks_lock:
            # Set to checkpoint state (unless dry run is active, which skips safety checkpoints)
            if dry_run:
                next_status = "sending"
                next_step = "Preparing dry-run outreach logger"
                next_progress = 90
            else:
                next_status = "checkpoint"
                next_step = "Awaiting safety checkpoint verification"
                next_progress = 85
                
            PIPELINE_TASKS[task_id].update({
                "status": next_status,
                "step": next_step,
                "progress": next_progress,
                "records": serialized_records
            })
        await cache_mgr.update_search_run_status(task_id, next_status)
            
        # If not dry run, pause and block worker thread until user confirms sends
        if not dry_run:
            while True:
                time.sleep(0.2)
                with tasks_lock:
                    if PIPELINE_TASKS[task_id]["confirmed"] or PIPELINE_TASKS[task_id]["status"] == "failed":
                        break
                        
        # 5. Outbound Sending
        with tasks_lock:
            if PIPELINE_TASKS[task_id]["status"] != "failed":
                PIPELINE_TASKS[task_id].update({
                    "status": "sending",
                    "step": "Sending outreach emails (Stage 4/4)",
                    "progress": 90
                })
        await cache_mgr.update_search_run_status(task_id, "sending")
                
        sent_count = 0
        failed_count = 0
        
        async def update_send_progress(index, total, rec):
            send_prog = 90 + int((index / total) * 10)
            with tasks_lock:
                PIPELINE_TASKS[task_id].update({
                    "progress": min(99, send_prog),
                    "step": f"Outbox: {rec.email_result.email} ({rec.send_status})"
                })
                
        # Send
        sent_count, failed_count = await pipeline.run_sending(
            records, 
            dry_run=dry_run, 
            progress_callback=update_send_progress
        )
        
        # Export CSV + JSON
        pipeline.export_results(records, task_id=task_id)
        
        # Compute final run stats
        end_time = time.time()
        duration = end_time - start_time
        cache_hits = sum(1 for r in resolved_leads if r[1].source == "cache")
        
        summary = {
            "companies_processed": len(companies),
            "contacts_found": len(contacts),
            "emails_verified": len(resolved_leads),
            "emails_sent": sent_count,
            "failures": failed_count,
            "cache_hits": cache_hits,
            "duration_seconds": round(duration, 2)
        }
        
        with tasks_lock:
            PIPELINE_TASKS[task_id].update({
                "status": "completed",
                "step": "Outreach pipeline run completed successfully.",
                "progress": 100,
                "summary": summary
            })
        await cache_mgr.update_search_run_status(task_id, "completed", emails_sent=sent_count)
            
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        logger.error(f"Error in background task {task_id}: {e}\n{tb}")
        with tasks_lock:
            PIPELINE_TASKS[task_id].update({
                "status": "failed",
                "step": f"Fatal Error: {str(e)}",
                "progress": 100,
                "error": str(e)
            })
        await cache_mgr.update_search_run_status(task_id, "failed", error_message=str(e))

# --- Django Views ---

def landing_page(request):
    """Renders the landing page showing current caching metrics and recent emails history."""
    # Query database sent history for dashboard log table
    db_path = settings.DATABASE_PATH
    history = []
    search_history = []
    cache_stats = {"companies": 0, "contacts": 0, "emails": 0, "sent": 0}
    
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            # Fetch recent sends
            cursor.execute("SELECT email, domain, subject, sent_at, status FROM email_history ORDER BY sent_at DESC LIMIT 10")
            for row in cursor.fetchall():
                history.append({
                    "email": row[0],
                    "domain": row[1],
                    "subject": row[2],
                    "sent_at": row[3],
                    "status": row[4]
                })
                
            # Fetch search run history
            cursor.execute("""
                SELECT task_id, domain, created_at, max_companies, max_contacts, dry_run, status, 
                       companies_found, contacts_found, emails_verified, emails_sent, cache_hits, error_message 
                FROM search_history ORDER BY created_at DESC LIMIT 20
            """)
            for row in cursor.fetchall():
                search_history.append({
                    "task_id": row[0],
                    "domain": row[1],
                    "created_at": row[2],
                    "max_companies": row[3],
                    "max_contacts": row[4],
                    "dry_run": bool(row[5]),
                    "status": row[6],
                    "companies_found": row[7],
                    "contacts_found": row[8],
                    "emails_verified": row[9],
                    "emails_sent": row[10],
                    "cache_hits": row[11],
                    "error_message": row[12]
                })
                
            # Fetch cache stats
            cursor.execute("SELECT COUNT(*) FROM company_cache")
            cache_stats["companies"] = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM contact_cache")
            cache_stats["contacts"] = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM email_cache")
            cache_stats["emails"] = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM email_history")
            cache_stats["sent"] = cursor.fetchone()[0]
            
            conn.close()
        except Exception:
            pass

    return render(request, 'index.html', {
        "history": history,
        "search_history": search_history,
        "cache_stats": cache_stats,
        "defaults": {
            "max_companies": settings.MAX_COMPANIES,
            "max_contacts": settings.MAX_CONTACTS,
            "provider": settings.EMAIL_PROVIDER
        }
    })

@csrf_exempt
def run_pipeline(request):
    """POST endpoint to trigger background pipeline thread."""
    if request.method != "POST":
        return JsonResponse({"error": "POST method required"}, status=405)
        
    domain = request.POST.get("domain", "").strip().lower()
    if not domain:
        return JsonResponse({"error": "Domain is required"}, status=400)
        
    try:
        max_companies = int(request.POST.get("max_companies", settings.MAX_COMPANIES))
        max_contacts = int(request.POST.get("max_contacts", settings.MAX_CONTACTS))
    except ValueError:
        return JsonResponse({"error": "Limits must be integers"}, status=400)
        
    dry_run = request.POST.get("dry_run") == "true"
    
    # Generate unique Task ID
    task_id = str(uuid.uuid4())
    
    # Register initial task state
    with tasks_lock:
        PIPELINE_TASKS[task_id] = {
            "task_id": task_id,
            "domain": domain,
            "status": "running",
            "step": "Initializing outreach pipeline",
            "progress": 5,
            "companies_found": 0,
            "contacts_found": 0,
            "emails_verified": 0,
            "records": [],
            "confirmed": False,
            "summary": None
        }
        
    # Start thread
    thread = threading.Thread(
        target=run_pipeline_worker,
        args=(task_id, domain, max_companies, max_contacts, dry_run)
    )
    thread.daemon = True
    thread.start()
    
    # Render progress view for UI redirection
    return render(request, 'run_progress.html', {"task_id": task_id, "domain": domain, "dry_run": dry_run})

def pipeline_status(request, task_id):
    """GET endpoint to return current JSON progress for a task."""
    with tasks_lock:
        task_data = PIPELINE_TASKS.get(task_id)
        
    if not task_data:
        return JsonResponse({"error": "Task not found"}, status=404)
        
    return JsonResponse(task_data)

@csrf_exempt
def confirm_send(request, task_id):
    """POST endpoint to bypass checkpoint and trigger outreach sending."""
    if request.method != "POST":
        return JsonResponse({"error": "POST method required"}, status=405)
        
    with tasks_lock:
        task_data = PIPELINE_TASKS.get(task_id)
        if not task_data:
            return JsonResponse({"error": "Task not found"}, status=404)
            
        # Set confirmed to true
        task_data["confirmed"] = True
        
    return JsonResponse({"success": True})

@csrf_exempt
def clear_cache(request):
    """POST endpoint to purge caches."""
    if request.method != "POST":
        return JsonResponse({"error": "POST method required"}, status=405)
        
    # Asynchronously run CacheManager.clear_cache()
    try:
        cache_mgr = CacheManager()
        loop = asyncio.new_event_loop()
        loop.run_until_complete(cache_mgr.clear_cache())
        loop.close()
        return JsonResponse({"success": True})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)

def download_json(request, task_id):
    """Serves the JSON export for a specific pipeline run."""
    with tasks_lock:
        task_data = PIPELINE_TASKS.get(task_id)
        
    # Attempt to load from file if not in-memory or to get full exported structure
    json_path = os.path.join("data", f"outreach_results_{task_id}.json")
    if os.path.exists(json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            response = JsonResponse(data, safe=False, json_dumps_params={'indent': 2})
            response['Content-Disposition'] = f'attachment; filename="outreach_results_{task_id}.json"'
            return response
        except Exception as e:
            logger.error(f"Error loading unique JSON export file: {e}")
            
    # Fallback to in-memory task data
    if not task_data:
        return JsonResponse({"error": "Task not found"}, status=404)
        
    records = task_data.get("records", [])
    export_data = []
    for r in records:
        export_data.append({
            "contact": {
                "full_name": r.get("name"),
                "job_title": r.get("role"),
                "company_domain": r.get("domain"),
                "priority_score": r.get("score"),
            },
            "email": {
                "email": r.get("email"),
                "source": r.get("source"),
            },
            "outreach": {
                "subject": r.get("subject"),
                "status": r.get("status"),
            }
        })
        
    response = JsonResponse(export_data, safe=False, json_dumps_params={'indent': 2})
    response['Content-Disposition'] = f'attachment; filename="outreach_results_{task_id}.json"'
    return response

def view_progress(request, task_id):
    """Renders the progress page for an existing task, restoring from cache if not in memory."""
    with tasks_lock:
        in_memory = task_id in PIPELINE_TASKS
        
    if not in_memory:
        db_path = settings.DATABASE_PATH
        if os.path.exists(db_path):
            try:
                conn = sqlite3.connect(db_path)
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT domain, dry_run, status, companies_found, contacts_found, emails_verified, emails_sent, cache_hits, error_message 
                    FROM search_history WHERE task_id = ?
                """, (task_id,))
                row = cursor.fetchone()
                if row:
                    domain = row[0]
                    dry_run = bool(row[1])
                    status = row[2]
                    
                    records = []
                    json_path = os.path.join("data", f"outreach_results_{task_id}.json")
                    if os.path.exists(json_path):
                        try:
                            with open(json_path, "r", encoding="utf-8") as f:
                                file_data = json.load(f)
                                for item in file_data:
                                    records.append({
                                        "name": item["contact"]["full_name"],
                                        "role": item["contact"]["job_title"],
                                        "domain": item["contact"]["company_domain"],
                                        "score": item["contact"]["priority_score"],
                                        "email": item["email"]["email"],
                                        "source": item["email"]["source"],
                                        "status": item["outreach"]["status"],
                                        "subject": item["outreach"]["subject"],
                                        "body": "Restored outreach personalized copy."
                                    })
                        except Exception:
                            pass
                    
                    with tasks_lock:
                        PIPELINE_TASKS[task_id] = {
                            "task_id": task_id,
                            "domain": domain,
                            "status": status,
                            "step": "Pipeline session loaded from history.",
                            "progress": 100 if status in ("completed", "failed") else (85 if status == "checkpoint" else 40),
                            "companies_found": row[3],
                            "contacts_found": row[4],
                            "emails_verified": row[5],
                            "records": records,
                            "confirmed": status == "completed",
                            "summary": {
                                "companies_processed": row[3],
                                "contacts_found": row[4],
                                "emails_verified": row[5],
                                "emails_sent": row[6],
                                "failures": row[5] - row[6] if status == "completed" else 0,
                                "cache_hits": row[7],
                                "duration_seconds": 0.0
                            } if status == "completed" else None,
                            "error": row[8]
                        }
                conn.close()
            except Exception as e:
                logger.error(f"Error restoring search run {task_id} from DB: {e}")

    with tasks_lock:
        task_data = PIPELINE_TASKS.get(task_id)
        
    if not task_data:
        return render(request, 'run_progress.html', {
            "task_id": task_id,
            "domain": "Unknown",
            "dry_run": True,
            "error_message": "Pipeline search execution ID was not found in persistent run history."
        })
        
    return render(request, 'run_progress.html', {
        "task_id": task_id,
        "domain": task_data.get("domain"),
        "dry_run": task_data.get("status") == "checkpoint" or task_data.get("summary") is None
    })
