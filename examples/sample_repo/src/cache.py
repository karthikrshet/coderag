"""Simple Redis-backed cache wrapper used across the API layer."""
from typing import Optional


class CacheClient:
    """Thin wrapper around a Redis-like key-value store."""

    def __init__(self, redis_conn):
        self.redis_conn = redis_conn

    def get(self, key: str) -> Optional[str]:
        return self.redis_conn.get(key)

    def set(self, key: str, value: str, ttl_seconds: int = 300) -> None:
        self.redis_conn.set(key, value, ex=ttl_seconds)

    def invalidate(self, key: str) -> None:
        self.redis_conn.delete(key)


class UserProfileCache(CacheClient):
    """Caches user profile lookups to reduce database load."""

    def get_profile(self, user_id: str) -> Optional[str]:
        return self.get(f"profile:{user_id}")

    def set_profile(self, user_id: str, profile_json: str) -> None:
        self.set(f"profile:{user_id}", profile_json, ttl_seconds=600)
