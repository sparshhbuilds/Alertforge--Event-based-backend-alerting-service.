from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    # The connection string for our PostgreSQL database
    DATABASE_URL: str = "postgresql://alertforge:alertforge_password@db:5432/alertforge_db"
    
    # The connection string for our Redis server (used for task queue and rate limiting)
    REDIS_URL: str = "redis://redis:6379/0"
    
    # Optional API key for Google Gemini AI to summarize alert storms
    GEMINI_API_KEY: Optional[str] = None

    # Optional URL to send alerts to a real Slack channel
    SLACK_WEBHOOK_URL: Optional[str] = None

    # Configuration for Mailhog, our local tool to capture and test email dispatches locally
    SMTP_HOST: str = "mailhog"
    SMTP_PORT: int = 1025
    ALERT_EMAIL_FROM: str = "alertforge@localhost"
    ALERT_EMAIL_TO: str = "oncall-team@localhost"

    class Config:
        # Pydantic will search for a local .env file first to populate these configurations
        env_file = ".env"
        case_sensitive = True

# Instantiated settings container loaded across the backend app
settings = Settings()

