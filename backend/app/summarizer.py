import datetime
import json
import logging
import google.generativeai as genai
from typing import Optional
from app.config import settings
from app.database import SessionLocal
from app import models

# Configure logger to output summarizer operations
logger = logging.getLogger(__name__)

def generate_ai_storm_digest() -> Optional[models.AlertDigest]:
    """
    AI Storm Summarizer:
    1. Looks back at alerts received in the last 5 minutes.
    2. If there are fewer than 5 unique alerts, we skip (no storm is active).
    3. If 5 or more unique alerts occurred, we define it as an "Alert Storm" (outage).
    4. Gathers the alert details, packages them into an AI prompt, and calls Google Gemini API.
    5. If no GEMINI_API_KEY is found, it automatically falls back to generating a clear mock report
       so the project works immediately out-of-the-box.
    6. Saves the generated summary report in the database.
    """
    db = SessionLocal()
    try:
        now = datetime.datetime.utcnow()
        five_minutes_ago = now - datetime.timedelta(minutes=5)
        
        # Step 1: Query database for unique alerts created within the 5-minute sliding window
        alerts = db.query(models.AlertEvent).filter(
            models.AlertEvent.created_at >= five_minutes_ago,
            models.AlertEvent.status != "SUPPRESSED"
        ).all()
        
        # Skip report generation if the alert count is below our storm threshold (5 alerts)
        if len(alerts) < 5:
            logger.info(f"Storm check completed. {len(alerts)} alerts found (threshold is 5). No storm active.")
            return None
            
        logger.warning(f"ALERT STORM DETECTED: {len(alerts)} alerts detected in 5m sliding window. Initiating AI compilation.")
        
        # Step 2: Calculate the distribution of alert severities (e.g. how many criticals vs warnings)
        # We also count any duplicate alerts that were suppressed during this period
        severity_dist = {}
        for a in alerts:
            severity_dist[a.severity] = severity_dist.get(a.severity, 0) + 1
            if a.dup_count > 0:
                severity_dist[a.severity] += a.dup_count
                
        # Step 3: Format the alerts list into clean, bulleted strings to feed into the AI
        alert_traces = []
        for idx, a in enumerate(alerts):
            alert_traces.append(
                f"- Service: {a.service} | Event: {a.event_type} | Severity: {a.severity} | "
                f"Suppressed Dups: {a.dup_count} | Error Message: {a.message}"
            )
            
        # Step 4: Write a detailed prompt instructing the AI how to summarize these technical alerts
        prompt = (
            "You are an elite DevOps & Systems reliability engineer. Our server infrastructure is experiencing a high-frequency alert storm. "
            "Analyze the alert telemetry traces below and write a concise, professional root-cause summary digest. "
            "Identify the root-cause service (e.g. if a database outage is triggering cascading gateway timeouts elsewhere), "
            "summarize the impacted components, and provide 3 clear, actionable remediation steps. "
            "Keep the report structured, readable, and under 3 paragraphs.\n\n"
            "Alert Telemetry Logs:\n"
            + "\n".join(alert_traces)
        )
        
        # Step 5: Send the prompt to Google Gemini AI, or use a mock local summary generator if no API key exists
        summary_text = ""
        if settings.GEMINI_API_KEY:
            try:
                genai.configure(api_key=settings.GEMINI_API_KEY)
                model = genai.GenerativeModel("gemini-1.5-flash")
                response = model.generate_content(prompt)
                summary_text = response.text.strip()
                logger.info("Successfully generated alert storm digest using Gemini API.")
            except Exception as e:
                logger.error(f"Gemini API invocation failed: {str(e)}")
                # Fail gracefully by writing a local fallback digest rather than crashing the task
                summary_text = (
                    f"### [Gemini LLM Unavailable] Storm Digest Fallback Report\n\n"
                    f"**Analysis:** An outage storm containing {len(alerts)} incidents was detected across "
                    f"`{', '.join(set(a.service for a in alerts))}`. The database API connection is throwing exceptions.\n\n"
                    f"**Remediation:** Check database pool bounds, Redis queue latency, and backend memory usages."
                )
        else:
            # Fallback mock summary engine when no Gemini API key is configured in .env
            services = list(set(a.service for a in alerts))
            event_types = list(set(a.event_type for a in alerts))
            summary_text = (
                f"### System Outage Alert Storm Summary (Local Fallback Engine)\n\n"
                f"**Root Cause Analysis:** A high frequency of alerts ({len(alerts)} events) has been detected in the last 5 minutes. "
                f"The incidents are concentrated around the following services: `{', '.join(services)}` with events related to `{', '.join(event_types)}`.\n\n"
                f"**Impacted Components:** Users may experience slow response rates or failed transactions. "
                f"Incidents distribution shows: {json.dumps(severity_dist)}.\n\n"
                f"**Remediation Steps:**\n"
                f"1. Check connection pool limits on PostgreSQL and Redis instances.\n"
                f"2. Restart container instance or scale workers for `{services[0]}` if resources are exhausted.\n"
                f"3. Verify network rules and CORS headers."
            )
            logger.info("Generated local fallback mock storm digest (GEMINI_API_KEY environment variable is empty).")

        # Step 6: Save the completed digest report in our PostgreSQL database
        digest = models.AlertDigest(
            summary=summary_text,
            severity_distribution=severity_dist,
            start_time=min(a.created_at for a in alerts),
            end_time=max(a.created_at for a in alerts)
        )
        db.add(digest)
        db.commit()
        db.refresh(digest)
        
        return digest
        
    except Exception as exc:
        db.rollback()
        logger.error(f"Error executing generate_ai_storm_digest: {str(exc)}")
        return None
    finally:
        db.close()

