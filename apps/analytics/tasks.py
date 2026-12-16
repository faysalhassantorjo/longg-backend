"""
Celery background tasks for Analytics.
Includes daily scheduled sync from Redis to PostgreSQL.
"""

import logging
from celery import shared_task

from .tracking import sync_analytics_from_redis

logger = logging.getLogger(__name__)


@shared_task(name="apps.analytics.tasks.sync_analytics_daily_task")
def sync_analytics_daily_task(target_date=None):
    """
    Daily task triggered by Celery Beat to flush Redis tracking metrics into PostgreSQL.
    """
    logger.info("Starting daily analytics sync from Redis...")
    result = sync_analytics_from_redis(target_date=target_date)
    logger.info(f"Daily analytics sync completed: {result}")
    return result
