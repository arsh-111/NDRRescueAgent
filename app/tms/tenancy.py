import hashlib


def fingerprint(api_key: str) -> str:
    """Stable, non-reversible tenant id. The only form of an API key we store or log."""
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]
