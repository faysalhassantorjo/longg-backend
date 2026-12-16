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
    3. Soft-deleted carts (e.g. merged guest carts) older than 7 days.

    Uses hard_delete so rows (and their items via DB-level cascade) are
    actually removed instead of piling up as soft-deleted records.
    """
    now = timezone.now()

    expired_qs = Cart.objects.filter(status='active', expires_at__lt=now)
    expired_count = expired_qs.count()
    expired_qs.hard_delete()

    seven_days_ago = now - timezone.timedelta(days=7)
    used_qs = Cart.objects.filter(status='used', updated_at__lt=seven_days_ago)
    used_count = used_qs.count()
    used_qs.hard_delete()

    deleted_qs = Cart.all_objects.dead().filter(deleted_at__lt=seven_days_ago)
    deleted_count = deleted_qs.count()
    deleted_qs.hard_delete()

    logger.info(
        f"Cart cleanup complete: {expired_count} expired, {used_count} used, "
        f"{deleted_count} deleted carts removed."
    )
    return f"Removed {expired_count} expired, {used_count} used, {deleted_count} deleted carts."
