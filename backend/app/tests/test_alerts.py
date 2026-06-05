import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.redis_client import redis_client, is_rate_limited

# Initialize FastAPI test client
client = TestClient(app)

@pytest.fixture(autouse=True)
def clean_redis():
    """
    Clears the Redis DB before and after each test case to isolate tests.
    """
    redis_client.flushdb()
    yield
    redis_client.flushdb()

# Test Case 1: Validate payload schema rules
def test_schema_validation() -> None:
    """
    Verifies that FastAPI properly validates input schemas, 
    returning HTTP 422 Unprocessable Entity for incorrect or missing parameters.
    """
    # Verify that missing required fields (like message or severity) are rejected
    response = client.post("/api/v1/alerts", json={
        "service": "auth-service"
    })
    assert response.status_code == 422

    # Verify that invalid severity levels (not matching INFO, WARNING, or CRITICAL) are rejected
    response = client.post("/api/v1/alerts", json={
        "service": "auth-service",
        "event_type": "db_timeout",
        "severity": "CRITICAL_ERROR",  # Invalid enum value
        "message": "Critical db timeout incident."
    })
    assert response.status_code == 422

# Test Case 2: In-memory alert deduplication logic
def test_deduplication_flow() -> None:
    """
    Verifies that our Redis deduplication logic catches identical alerts 
    sent in rapid succession and groups them under the parent alert record.
    """
    payload = {
        "service": "billing-service",
        "event_type": "payment_failure",
        "severity": "CRITICAL",
        "message": "Payment processing connection pool exhausted."
    }

    # Step 1: Send the alert the first time. It should be accepted as a new unique alert.
    res1 = client.post("/api/v1/alerts", json=payload)
    assert res1.status_code == 202
    data1 = res1.json()
    assert data1["status"] == "accepted"
    assert "tracking_id" in data1

    # Step 2: Send the identical alert immediately after. It should be recognized as a duplicate and suppressed.
    res2 = client.post("/api/v1/alerts", json=payload)
    assert res2.status_code == 202
    data2 = res2.json()
    assert data2["status"] == "suppressed"
    assert data2["tracking_id"] == data1["tracking_id"]

# Test Case 3: Sliding-window rate limiter
def test_rate_limiting_logic() -> None:
    """
    Verifies that our Redis Sorted Set sliding-window rate limiter 
    correctly tracks and blocks requests once the threshold limit is reached.
    """
    test_channel = "test_alert_channel"
    redis_client.delete(f"rate_limit:{test_channel}")

    # Set threshold: max 2 requests per 60 seconds
    assert is_rate_limited(test_channel, limit=2, window_seconds=60) is False  # Attempt 1: Under limit (Allowed)
    assert is_rate_limited(test_channel, limit=2, window_seconds=60) is False  # Attempt 2: Under limit (Allowed)
    assert is_rate_limited(test_channel, limit=2, window_seconds=60) is True   # Attempt 3: Over limit (Blocked/Rate Limited)

