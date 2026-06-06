import sys
import os
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
import django
from django.test import Client

# Inject web_dashboard directory into path so settings can be imported
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "web_dashboard")))

# Configure Django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'web_dashboard.settings')
django.setup()

def test_landing_page(override_settings):
    client = Client()
    response = client.get('/')
    assert response.status_code == 200
    assert b"Outreach Dashboard" in response.content
    assert b"Cached Companies" in response.content


def test_clear_cache_view():
    client = Client()
    
    # Mock CacheManager clear_cache
    with patch("web_dashboard.views.CacheManager.clear_cache", new_callable=AsyncMock) as mock_clear:
        response = client.post('/pipeline/clear-cache/')
        assert response.status_code == 200
        assert response.json() == {"success": True}


def test_run_pipeline_invalid_post():
    client = Client()
    # POST without domain
    response = client.post('/pipeline/run/')
    assert response.status_code == 400
    assert "Domain is required" in response.json().get("error")


def test_run_pipeline_success():
    client = Client()
    
    # Mock threading.Thread to verify it starts and doesn't run the actual work
    with patch("threading.Thread.start") as mock_start:
        response = client.post('/pipeline/run/', {
            "domain": "test.com",
            "max_companies": "3",
            "max_contacts": "10",
            "dry_run": "true"
        })
        assert response.status_code == 200
        assert b"Pipeline Status" in response.content
        assert b"test.com" in response.content
        assert mock_start.called


def test_pipeline_status_not_found():
    client = Client()
    response = client.get('/pipeline/status/invalid-task-id/')
    assert response.status_code == 404
    assert "Task not found" in response.json().get("error")


def test_pipeline_status_and_confirm():
    client = Client()
    from web_dashboard.views import PIPELINE_TASKS
    
    task_id = "test-task-123"
    PIPELINE_TASKS[task_id] = {
        "status": "checkpoint",
        "progress": 85,
        "step": "Awaiting safety checkpoint",
        "confirmed": False
    }
    
    # 1. Fetch status
    response = client.get(f'/pipeline/status/{task_id}/')
    assert response.status_code == 200
    assert response.json().get("status") == "checkpoint"
    
    # 2. Confirm sends
    confirm_response = client.post(f'/pipeline/confirm/{task_id}/')
    assert confirm_response.status_code == 200
    assert confirm_response.json() == {"success": True}
    assert PIPELINE_TASKS[task_id]["confirmed"] is True
    
    # Cleanup task registry
    del PIPELINE_TASKS[task_id]


def test_pipeline_download_json():
    client = Client()
    from web_dashboard.views import PIPELINE_TASKS
    
    task_id = "test-download-task"
    PIPELINE_TASKS[task_id] = {
        "status": "completed",
        "domain": "test.com",
        "records": [
            {
                "name": "Jane Doe",
                "role": "CEO",
                "domain": "test.com",
                "score": 10,
                "email": "jane@test.com",
                "source": "apollo",
                "status": "pending",
                "subject": "Hello Jane",
                "body": "Hi Jane, I noticed test.com..."
            }
        ]
    }
    
    # Run request
    response = client.get(f'/pipeline/download/{task_id}/')
    assert response.status_code == 200
    assert response['Content-Disposition'] == f'attachment; filename="outreach_results_{task_id}.json"'
    
    data = response.json()
    assert len(data) == 1
    assert data[0]["contact"]["full_name"] == "Jane Doe"
    assert data[0]["email"]["email"] == "jane@test.com"
    
    # Cleanup task registry
    del PIPELINE_TASKS[task_id]


def test_view_progress_restore():
    client = Client()
    # Mock database to return a run record
    import sqlite3
    from app.config.settings import settings
    
    task_id = "db-restore-task-123"
    db_path = settings.DATABASE_PATH
    
    # Insert a dummy record in search_history
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS search_history (
            task_id TEXT PRIMARY KEY,
            domain TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            max_companies INTEGER,
            max_contacts INTEGER,
            dry_run INTEGER,
            status TEXT,
            companies_found INTEGER DEFAULT 0,
            contacts_found INTEGER DEFAULT 0,
            emails_verified INTEGER DEFAULT 0,
            emails_sent INTEGER DEFAULT 0,
            cache_hits INTEGER DEFAULT 0,
            error_message TEXT
        )
    """)
    cursor.execute("""
        INSERT OR REPLACE INTO search_history (task_id, domain, dry_run, status, companies_found, contacts_found, emails_verified, emails_sent, cache_hits)
        VALUES (?, 'test-restore.com', 1, 'completed', 2, 5, 3, 3, 1)
    """, (task_id,))
    conn.commit()
    conn.close()
    
    # Request view_progress
    response = client.get(f'/pipeline/progress/{task_id}/')
    assert response.status_code == 200
    assert b"Pipeline Status" in response.content
    assert b"test-restore.com" in response.content
    
    # Clean up DB
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM search_history WHERE task_id = ?", (task_id,))
    conn.commit()
    conn.close()
