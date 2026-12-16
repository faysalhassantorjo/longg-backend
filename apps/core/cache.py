"""Centralized Redis-backed cache helpers with graceful DB fallback."""

import logging
import os

import redis
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

DEFAULT_CACHE_TTL = 60 * 20  # 20 minutes

_redis_pool = None


def get_redis_client(db=None):
    """Return a pooled Redis client for pattern operations, or None if unavailable."""
    if not getattr(settings, "USE_REDIS", False):
        return None
    global _redis_pool
    cache_db = getattr(settings, "REDIS_CACHE_DB", int(os.getenv("REDIS_CACHE_DB", 3))) if db is None else db
    host = getattr(settings, "REDIS_HOST", os.getenv("REDIS_HOST", "redis"))
    port = getattr(settings, "REDIS_PORT", int(os.getenv("REDIS_PORT", 6379)))
    try:
        if _redis_pool is None or db is not None:
            pool = redis.ConnectionPool(
                host=host,
                port=port,
                db=cache_db,
                socket_connect_timeout=2,
                socket_timeout=2,
                max_connections=20,
                decode_responses=True,
            )
            if db is not None:
                return redis.Redis(connection_pool=pool)
            _redis_pool = pool
        return redis.Redis(connection_pool=_redis_pool)
    except Exception as exc:
        logger.warning(f"Failed to initialize Redis client: {exc}")
        return None


def safe_cache_get(key, default=None):
    """Fetch a value from Django's cache, returning default if Redis is unavailable."""
    try:
        return cache.get(key, default)
    except Exception as exc:
        logger.warning(f"Cache get failed for key '{key}': {exc}")
        return default


def safe_cache_set(key, value, timeout=DEFAULT_CACHE_TTL):
    """Store a value in Django's cache without raising if Redis is unavailable."""
    try:
        cache.set(key, value, timeout=timeout)
        return True
    except Exception as exc:
        logger.warning(f"Cache set failed for key '{key}': {exc}")
        return False


def safe_cache_delete(*keys):
    """Delete one or more keys from Django's cache without raising."""
    if not keys:
        return
    try:
        cache.delete_many(list(keys))
    except Exception as exc:
        logger.warning(f"Cache delete failed for keys {keys}: {exc}")


def safe_cache_delete_pattern(pattern):
    """Delete all Redis keys matching pattern (including Django key prefixes)."""
    client = get_redis_client()
    if client is None:
        return
    try:
        batch = []
        for key in client.scan_iter(match=f"*{pattern}"):
            batch.append(key)
            if len(batch) >= 100:
                client.delete(*batch)
                batch.clear()
        if batch:
            client.delete(*batch)
    except Exception as exc:
        logger.warning(f"Cache pattern delete failed for '{pattern}': {exc}")


def invalidate_storefront_cache(product_slug=None, category_id=None, collection_id=None):
    """Invalidate storefront caches affected by product, category, or collection changes."""
    keys = ["home", "categories"]
    if product_slug:
        keys.append(f"product_{product_slug}")
    if category_id:
        keys.append(f"category_base_data_{category_id}")

    safe_cache_delete(*keys)

    if not category_id:
        safe_cache_delete_pattern("category_base_data_*")

    if collection_id:
        safe_cache_delete_pattern(f"collection_product_{collection_id}_page_*")
    else:
        safe_cache_delete_pattern("collection_product_*")
