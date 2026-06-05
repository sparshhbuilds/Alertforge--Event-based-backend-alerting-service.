from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime
from typing import Optional
from enum import Enum

# Define an Enum to restrict and validate the allowed severity levels
class SeverityEnum(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"

# Pydantic schema for incoming request payloads. 
# Ensures incoming requests have correct types, field lengths, and severity values before saving.
class AlertCreate(BaseModel):
    service: str = Field(..., max_length=100, description="The name of the service triggering the alert (e.g. 'auth-service')", examples=["payment-service"])
    event_type: str = Field(..., max_length=100, description="The category/type of incident event", examples=["db_timeout"])
    severity: SeverityEnum = Field(..., description="Alert severity level (INFO, WARNING, or CRITICAL)")
    message: str = Field(..., description="Detailed description of the incident")

# Pydantic schema for outgoing API responses.
# Defines the exact structure and keys that will be returned to the frontend.
class AlertResponse(BaseModel):
    id: int
    service: str
    event_type: str
    severity: str
    message: str
    status: str
    fingerprint: str
    dup_count: int
    created_at: datetime
    updated_at: datetime

    # Pydantic v2 configuration to allow parsing SQLAlchemy ORM objects into JSON responses
    model_config = ConfigDict(from_attributes=True)

