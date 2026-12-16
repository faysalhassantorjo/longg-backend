import logging
from celery import shared_task

from .services.discord import send_order_to_discord_notification
from .services.email import send_order_confirmation_email

logger = logging.getLogger(__name__)


@shared_task
def send_notification_discord(order_id):
    try:
        send_order_to_discord_notification(order_id=order_id)
        return "Discord notification sent"
    except Exception as e:
        logger.error(f"Discord notification error for order {order_id}: {e}")
        return f"Error: {e}"


@shared_task
def send_order_confirmation_email_task(order_id):
    """Send order confirmation email to customer."""
    try:
        from .models import Order
        order = (
            Order.objects
            .select_related('shipping_address')
            .prefetch_related('items__addons')
            .filter(order_id=order_id)
            .first()
        )
        if not order:
            logger.warning(f"Order {order_id} not found, skipping email.")
            return "Order not found"

        sent = send_order_confirmation_email(order)
        if sent:
            return f"Email sent for order {order_id}"
        return f"Email skipped/failed for order {order_id}"
    except Exception as e:
        logger.error(f"Failed to send confirmation email for order {order_id}: {e}")
        return f"Error sending email: {e}"
