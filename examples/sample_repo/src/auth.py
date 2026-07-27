"""JWT authentication utilities for the sample app."""
import hashlib
import hmac
import time


class TokenExpiredError(Exception):
    """Raised when a JWT has passed its expiry time."""


class AuthService:
    """Handles JWT issuance and verification for API requests."""

    def __init__(self, secret_key: str):
        self.secret_key = secret_key

    def issue_token(self, user_id: str, ttl_seconds: int = 3600) -> str:
        """Create a signed token for the given user."""
        expiry = int(time.time()) + ttl_seconds
        payload = f"{user_id}:{expiry}"
        signature = self._sign(payload)
        return f"{payload}:{signature}"

    def verify_token(self, token: str) -> str:
        """Verify a token's signature and expiry, returning the user id."""
        user_id, expiry, signature = token.split(":")
        payload = f"{user_id}:{expiry}"
        if not hmac.compare_digest(signature, self._sign(payload)):
            raise ValueError("Invalid token signature")
        if int(expiry) < time.time():
            raise TokenExpiredError("Token has expired")
        return user_id

    def _sign(self, payload: str) -> str:
        return hmac.new(self.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
