"""Rate limiting configuration"""
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

def init_rate_limiter(app):
    """Initialize rate limiter for Flask app"""
    limiter = Limiter(
        app=app,
        key_func=get_remote_address,
        default_limits=None,  # No default limits - apply only to specific routes
        storage_uri="memory://"
    )
    return limiter

# Rate limit for public verification endpoints: 5 requests per minute
PUBLIC_VERIFY_LIMIT = "5 per minute"

