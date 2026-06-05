import hashlib
import time
import redis
from typing import Tuple, Optional
from app.config import settings

# Initialize the Redis connection client. decode_responses=True makes Redis return Python strings instead of raw bytes.
redis_client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

def generate_fingerprint(service: str, event_type: str, severity: str) -> str:
    """
    Generates a unique signature hash (SHA-256) based on the service name, event type, and severity.
    This acts as a unique ID to identify similar incoming alert events.
    """
    # Normalize strings (remove spaces, convert casing) so minor differences don't result in different hashes
    raw_signature = f"{service.strip().lower()}:{event_type.strip().lower()}:{severity.strip().upper()}"
    return hashlib.sha256(raw_signature.encode("utf-8")).hexdigest()

def check_and_suppress_alert(service: str, event_type: str, severity: str) -> Tuple[bool, str, Optional[int]]:
    """
    Deduplication Check: Looks in Redis to see if an alert with the same fingerprint was already
    received in the last 60 seconds.
    
    Returns:
        is_duplicate (bool): True if this alert is a duplicate and should be suppressed.
        fingerprint (str): The unique SHA-256 fingerprint hash.
        active_parent_id (int | None): The database ID of the original alert (parent) to group under.
    """
    fingerprint = generate_fingerprint(service, event_type, severity)
    redis_key = f"active_alert_id:{fingerprint}"
    
    # Check if this fingerprint has an active key stored in Redis
    parent_id = redis_client.get(redis_key)
    
    if parent_id is not None:
        # Key exists: This is a duplicate alert within the active TTL window
        return True, fingerprint, int(parent_id)
        
    # Key doesn't exist: This is a new, unique alert event
    return False, fingerprint, None

def register_active_alert(fingerprint: str, alert_id: int, window_seconds: int = 60) -> None:
    """
    Registers a new alert fingerprint in Redis with a 60-second Time-To-Live (TTL).
    Any identical incoming alerts during this window will be flagged as duplicates of this parent alert.
    """
    redis_key = f"active_alert_id:{fingerprint}"
    redis_client.set(redis_key, alert_id, ex=window_seconds)

def is_rate_limited(channel: str, limit: int = 5, window_seconds: int = 60) -> bool:
    """
    Sliding-Window Rate Limiter: Protects third-party channels (like Slack and Email) from being spammed.
    Uses a Redis Sorted Set (ZSET) where scores and values are timestamps of sent notifications.
    
    Returns:
        bool: True if we have hit the rate limit (block dispatch), False if we are allowed to dispatch.
    """
    key = f"rate_limit:{channel}"
    now = time.time()
    clear_before = now - window_seconds
    
    # Step 1: Remove all notification timestamps older than our sliding window threshold (e.g. older than 60s)
    redis_client.zremrangebyscore(key, 0, clear_before)
    
    # Step 2: Count how many notifications were dispatched within this current window
    current_count = redis_client.zcard(key)
    
    # Step 3: If we reached the limit, block further dispatches
    if current_count >= limit:
        return True
        
    # Step 4: Under the limit: add the current timestamp to the sorted set
    # Using a transaction pipeline to group ZADD and EXPIRE commands together
    pipe = redis_client.pipeline()
    pipe.zadd(key, {str(now): now})
    pipe.expire(key, window_seconds + 5) # Set key expiry slightly longer than the window to clean up unused sets
    pipe.execute()
    
    return False


