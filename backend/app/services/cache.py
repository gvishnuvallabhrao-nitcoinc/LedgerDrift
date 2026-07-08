import hashlib
import json

import redis

from app.core.config import get_settings

settings = get_settings()
_redis_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


def contract_text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get_cached_extraction(text_hash: str) -> list[dict] | None:
    raw = get_redis().get(f"extraction:{text_hash}")
    return json.loads(raw) if raw else None


def set_cached_extraction(text_hash: str, terms: list[dict], ttl_seconds: int = 60 * 60 * 24 * 30) -> None:
    get_redis().set(f"extraction:{text_hash}", json.dumps(terms), ex=ttl_seconds)
