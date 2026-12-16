import logging
from celery import shared_task
from django.utils import timezone
from .models import Cart

logger = logging.getLogger(__name__)


@shared_task
def cleanup_expired_and_used_carts():
    """
    Periodic task to clean up:
    1. Active carts that have expired (past expires_at date).
    2. Used carts that were completed more than 7 days ago.
    """
    now = timezone.now()

    # Delete expired active carts
    expired_qs = Cart.objects.filter(status='active', expires_at__lt=now)
    expired_count = expired_qs.count()
    expired_qs.delete()

    # Delete completed/used carts older than 7 days
    seven_days_ago = now - timezone.timedelta(days=7)
    used_qs = Cart.objects.filter(status='used', updated_at__lt=seven_days_ago)
    used_count = used_qs.count()
    used_qs.delete()

    logger.info(f"Cart cleanup complete: {expired_count} expired carts removed, {used_count} used carts removed.")
    return f"Removed {expired_count} expired and {used_count} used carts."
