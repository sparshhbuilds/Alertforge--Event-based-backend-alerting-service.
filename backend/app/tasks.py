import datetime
import logging
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import httpx
from celery.exceptions import MaxRetriesExceededError
from app.worker import celery_app
from app.database import SessionLocal
from app import models
from app.config import settings
from app.redis_client import is_rate_limited

# Configure logger to print worker activity logs inside Docker terminal outputs
logger = logging.getLogger(__name__)

def dispatch_to_slack(service: str, severity: str, message: str) -> None:
    """
    Slack Dispatcher: Sends a styled incident notification message to Slack.
    Uses incoming Slack webhooks. If the user hasn't set up a Slack webhook URL in .env,
    it will write a log message to the terminal and skip sending without raising errors.
    """
    if not settings.SLACK_WEBHOOK_URL:
        logger.info(f"[Slack] No SLACK_WEBHOOK_URL configured. Skipping Slack dispatch for '{service}'.")
        return

    # Choose a color symbol based on the alert severity level
    severity_emoji = {"INFO": "ℹ️", "WARNING": "⚠️", "CRITICAL": "🔴"}.get(severity, "📢")
    
    # Slack block payload structure
    payload = {
        "text": f"{severity_emoji} *AlertForge Incident Alert*",
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{severity_emoji} {severity} Alert — {service}"}
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Service:*\n`{service}`"},
                    {"type": "mrkdwn", "text": f"*Severity:*\n`{severity}`"},
                ]
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Message:*\n{message}"}
            },
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"_Dispatched by AlertForge Event Engine at {datetime.datetime.utcnow().strftime('%H:%M:%S UTC')}_"}
                ]
            }
        ]
    }

    # Make the HTTP POST call to Slack
    response = httpx.post(settings.SLACK_WEBHOOK_URL, json=payload, timeout=10)
    if response.status_code != 200:
        raise RuntimeError(f"Slack Webhook returned HTTP {response.status_code}: {response.text}")
    
    logger.info(f"[Slack] Alert dispatched to Slack channel for service: '{service}'.")

def dispatch_to_email(service: str, severity: str, message: str) -> None:
    """
    Email Dispatcher: Sends a styled HTML notification email.
    Connects to our local Mailhog container via SMTP. Mailhog intercepts all outgoing emails
    and renders them in a mock web inbox accessible at http://localhost:8025.
    """
    subject = f"[AlertForge] {severity} Incident — {service}"

    email = MIMEMultipart("alternative")
    email["Subject"] = subject
    email["From"] = settings.ALERT_EMAIL_FROM
    email["To"] = settings.ALERT_EMAIL_TO

    # Create the HTML structure with a clean dark theme
    html_body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; background: #0a0b0d; color: #f0f2f5; padding: 20px;">
        <h2 style="color: #3b82f6;">⚡ AlertForge Incident Notification</h2>
        <table style="border-collapse: collapse; width: 100%;">
            <tr><td style="padding: 8px; color: #8b95a5;">Service</td><td style="padding: 8px; font-weight: bold;">{service}</td></tr>
            <tr><td style="padding: 8px; color: #8b95a5;">Severity</td><td style="padding: 8px; font-weight: bold; color: {'#ef4444' if severity == 'CRITICAL' else '#f59e0b' if severity == 'WARNING' else '#3b82f6'};">{severity}</td></tr>
            <tr><td style="padding: 8px; color: #8b95a5;">Message</td><td style="padding: 8px;">{message}</td></tr>
            <tr><td style="padding: 8px; color: #8b95a5;">Timestamp</td><td style="padding: 8px;">{datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}</td></tr>
        </table>
        <p style="margin-top: 20px; color: #6b7280; font-size: 12px;">Dispatched by AlertForge Event Engine</p>
    </body>
    </html>
    """
    email.attach(MIMEText(html_body, "html"))

    # Establish SMTP connection and deliver
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
        server.sendmail(settings.ALERT_EMAIL_FROM, settings.ALERT_EMAIL_TO, email.as_string())

    logger.info(f"[Email] Alert email sent to Mailhog for service: '{service}'. View at http://localhost:8025")

def dispatch_notifications(service: str, severity: str, message: str) -> None:
    """
    Notification Dispatcher Orchestrator:
    1. Checks the Redis-based sliding-window rate limiters. Enforces a maximum rate (5 alerts per channel per minute).
    2. If the user checked the manual failure simulation boxes on the frontend, it injects artificial errors.
    3. Triggers Slack and Email notification functions.
    """
    msg_lower = message.lower()

    # Channel 1: Slack Webhook Ingestion & Rate Limit Control
    logger.info(f"[Slack] Checking rate limit for service: '{service}'...")
    if is_rate_limited("slack", limit=5, window_seconds=60):
        # Triggered if more than 5 alerts are dispatched to Slack within a rolling 60-second window
        raise RuntimeError("Slack API Rate Limit Exceeded (max 5 alerts/min)")

    # Simulate artificial Slack failures if requested via frontend message flags
    if "fail_slack" in msg_lower or "fail_all" in msg_lower:
        raise RuntimeError("Slack Webhook API responded with status 503 (Service Unavailable)")
    dispatch_to_slack(service, severity, message)

    # Channel 2: Email SMTP Ingestion & Rate Limit Control
    logger.info(f"[Email] Checking rate limit for service: '{service}'...")
    if is_rate_limited("email", limit=5, window_seconds=60):
        # Triggered if more than 5 emails are dispatched within a rolling 60-second window
        raise RuntimeError("Email SMTP Rate Limit Exceeded (max 5 alerts/min)")

    # Simulate artificial SMTP failures if requested via frontend message flags
    if "fail_email" in msg_lower or "fail_all" in msg_lower:
        raise RuntimeError("SMTP gateway connection timed out on port 587")
    dispatch_to_email(service, severity, message)


# Background Task Runner: max_retries=3 means Celery will run the task up to 4 times total before giving up
@celery_app.task(bind=True, max_retries=3)
def process_alert_task(self, alert_id: int) -> None:
    """
    Main Celery Task Worker:
    1. Loads the AlertEvent from the database.
    2. Tries to send out notifications via the dispatchers.
    3. If an error is caught (e.g. rate limit hit, api outage, injected failure), calculates a backoff delay
       using exponential math (2^retry_number seconds: 1s, then 2s, then 4s, then 8s) and retries the task.
    4. If the task fails on all 4 attempts, moves the alert to status "DLQ" and saves the failure reasons 
       in the Dead Letter Queue database table for troubleshooting.
    """
    db = SessionLocal()
    alert = db.query(models.AlertEvent).filter(models.AlertEvent.id == alert_id).first()
    
    if not alert:
        logger.error(f"Alert ID {alert_id} not found in PostgreSQL Database.")
        db.close()
        return

    try:
        # Update alert status to PROCESSING
        alert.status = "PROCESSING"
        db.commit()
        
        # Dispatch notifications
        dispatch_notifications(
            service=alert.service,
            severity=alert.severity,
            message=alert.message
        )
        
        # Mark as completed on successful dispatches
        alert.status = "DISPATCHED"
        alert.updated_at = datetime.datetime.utcnow()
        db.commit()
        logger.info(f"Alert ID {alert_id} successfully processed and dispatched.")

    except Exception as exc:
        db.rollback()
        current_retry = self.request.retries
        
        # Exponential backoff calculation: 2^0 = 1s, 2^1 = 2s, 2^2 = 4s, etc.
        backoff_countdown = 2 ** current_retry
        
        logger.warning(
            f"Failed to dispatch Alert ID {alert_id} (Attempt {current_retry + 1}/4). "
            f"Retrying in {backoff_countdown} seconds. Reason: {str(exc)}"
        )
        
        try:
            # Re-queue the task into Redis with the calculated countdown delay
            self.retry(exc=exc, countdown=backoff_countdown)
        except MaxRetriesExceededError:
            # Reached max retries: route this alert to the Dead Letter Queue (DLQ)
            logger.error(f"Alert ID {alert_id} failed after maximum retries. Routing to Dead Letter Queue.")
            
            # Update parent AlertEvent state to DLQ (marks it red in frontend logs)
            alert.status = "DLQ"
            alert.updated_at = datetime.datetime.utcnow()
            
            # Save the failed alert payload and error logs to the DeadLetterQueue database table
            dlq_record = models.DeadLetterQueue(
                alert_event_id=alert.id,
                reason=str(exc),
                payload={
                    "id": alert.id,
                    "service": alert.service,
                    "event_type": alert.event_type,
                    "severity": alert.severity,
                    "message": alert.message,
                    "dup_count": alert.dup_count,
                    "fingerprint": alert.fingerprint
                }
            )
            db.add(dlq_record)
            db.commit()
            
    finally:
        db.close()

@celery_app.task
def run_storm_summarizer_task() -> None:
    """
    Scheduled Beat Task: Executed automatically once every 60 seconds by Celery Beat.
    Calls our AI incident compiler module to cluster active alert storms and write summary reports.
    """
    from app.summarizer import generate_ai_storm_digest
    logger.info("Executing periodic Celery Beat Alert Storm Summarizer...")
    digest = generate_ai_storm_digest()
    if digest:
        logger.info(f"Storm incident digest successfully compiled. Digest ID: {digest.id}")
    else:
        logger.info("Storm check completed. No storm active or digest generation skipped.")


