from fastapi import FastAPI, Depends, HTTPException, status, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from typing import List, Optional
import datetime

from app.database import engine, Base, get_db
from app import models, schemas, redis_client
# Celery background tasks
from app.tasks import process_alert_task

# Initialize database tables automatically using SQLAlchemy models on startup
Base.metadata.create_all(bind=engine)

app = FastAPI(title="AlertForge: Event-Driven Alerting Engine")

# CORS middleware configuration: allows the React frontend (running on a different port)
# to make network requests to this FastAPI backend without security blocks
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def health_check():
    """
    Simple health check endpoint to verify that the API server is up and running.
    """
    return {"status": "healthy", "service": "AlertForge Engine"}

@app.post("/api/v1/alerts", status_code=status.HTTP_202_ACCEPTED)
def ingest_alert(alert: schemas.AlertCreate, db: Session = Depends(get_db)):
    """
    Main Alert Ingestion Endpoint:
    1. Receives an alert payload and generates a unique fingerprint hash.
    2. Checks Redis to see if an identical alert has arrived in the last 60 seconds (Deduplication).
    3. If it's a duplicate, we suppress it (incrementing the counter on the original database record).
    4. If it's unique, we save it as a new alert record, cache its ID in Redis, and delegate the notification
       dispatching work to Celery background workers. Returns HTTP 202 Accepted immediately.
    """
    # Step 1: Check Redis cache for active duplicate alert signatures
    is_duplicate, fingerprint, parent_id = redis_client.check_and_suppress_alert(
        service=alert.service,
        event_type=alert.event_type,
        severity=alert.severity
    )
    
    if is_duplicate and parent_id is not None:
        # Increment the duplicate counter of the original parent alert database record
        parent_alert = db.query(models.AlertEvent).filter(models.AlertEvent.id == parent_id).first()
        if parent_alert:
            parent_alert.dup_count += 1
            parent_alert.updated_at = datetime.datetime.utcnow()
            db.commit()
            
            return {
                "status": "suppressed",
                "tracking_id": parent_id,
                "fingerprint": fingerprint,
                "message": f"Duplicate alert suppressed. Incremented counter on parent event ID {parent_id}."
            }

    # Step 2: New Unique Alert - Save the record in the database
    db_alert = models.AlertEvent(
        service=alert.service.strip(),
        event_type=alert.event_type.strip(),
        severity=alert.severity,
        message=alert.message.strip(),
        status="PENDING",
        fingerprint=fingerprint,
        dup_count=0
    )
    db.add(db_alert)
    db.commit()
    db.refresh(db_alert)
    
    # Step 3: Cache the new alert's DB ID in Redis with a 60-second time-to-live (TTL) to act as a suppression key
    redis_client.register_active_alert(fingerprint, db_alert.id, window_seconds=60)
    
    # Step 4: Dispatch the alert processing task asynchronously to Celery background workers
    process_alert_task.delay(db_alert.id)
    
    return {
        "status": "accepted",
        "tracking_id": db_alert.id,
        "fingerprint": fingerprint,
        "message": "Alert accepted and queued for background processing."
    }

@app.get("/api/v1/alerts", response_model=List[schemas.AlertResponse])
def get_alerts(
    service: Optional[str] = None,
    severity: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """
    History Endpoint: Fetches alert event history logs. Supports pagination and filters.
    Used by the dashboard UI to display the telemetry feed.
    """
    query = db.query(models.AlertEvent)
    
    if service:
        query = query.filter(models.AlertEvent.service == service)
    if severity:
        query = query.filter(models.AlertEvent.severity == severity)
    if status:
        query = query.filter(models.AlertEvent.status == status)
        
    return query.order_by(models.AlertEvent.created_at.desc()).offset(offset).limit(limit).all()

@app.get("/api/v1/digests")
def get_digests(
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """
    AI Reports Endpoint: Fetches compiled AI incident digests.
    """
    return db.query(models.AlertDigest).order_by(models.AlertDigest.created_at.desc()).offset(offset).limit(limit).all()

@app.post("/api/v1/alerts/simulate-storm", status_code=status.HTTP_202_ACCEPTED)
def simulate_storm(db: Session = Depends(get_db)):
    """
    Simulation Endpoint: Automatically triggers 12 mixed alerts in parallel.
    Fires overlapping signatures to demonstrate Redis deduplication, rate-limiting, and AI digests.
    """
    storm_services = ["payment-gateway", "auth-service", "postgres-db"]
    storm_events = ["connection_refused", "timeout_threshold_reached", "out_of_memory"]
    
    results = []
    for i in range(12):
        # Pick details in a rotating manner to ensure duplicate signatures are generated
        service = storm_services[i % 3]
        event_type = storm_events[0] if i < 8 else storm_events[i % 3]
        severity = "CRITICAL" if i % 2 == 0 else "WARNING"
        
        payload = schemas.AlertCreate(
            service=service,
            event_type=event_type,
            severity=severity,
            message=f"Storm event {i+1}/12: Critical incident simulation triggered."
        )
        
        # Call ingestion helper internally
        res = ingest_alert(payload, db)
        results.append(res)
        
    return {"message": "Storm simulation initiated.", "actions": results}

@app.post("/api/v1/digests/summarize")
def trigger_summarize():
    """
    AI Manual Compiler Endpoint: Triggers the storm summarizer immediately on-demand
    instead of waiting for the 60-second scheduled background runner.
    """
    from app.summarizer import generate_ai_storm_digest
    digest = generate_ai_storm_digest()
    if digest:
        return {
            "status": "created",
            "digest_id": digest.id,
            "summary": digest.summary,
            "severity_distribution": digest.severity_distribution
        }
    return {
        "status": "skipped",
        "message": "No storm active (fewer than 5 unique alerts in the last 5 minutes)."
    }


