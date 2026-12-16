import logging
from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from .utils import send_order_to_discord_notification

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
        order = Order.objects.select_related('shipping_address').prefetch_related('items__addons').filter(order_id=order_id).first()
        if not order or not hasattr(order, 'shipping_address') or not order.shipping_address.email:
            logger.info(f"No recipient email found for order {order_id}, skipping email.")
            return "No email provided"

        recipient = order.shipping_address.email
        subject = f"Order Confirmation #{order.order_id} - Longg Fashion"

        context = {
            'order': order,
            'items': order.items.all(),
            'shipping': order.shipping_address,
        }

        html_content = render_to_string('order/email/order_confirmation.html', context)
        plain_content = f"Thank you for your order #{order.order_id} at Longg Fashion!\nTotal Payable: {order.total_payable_amount} ৳\nPayment Method: Cash On Delivery\nWe will process your order soon!"

        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', getattr(settings, 'EMAIL_HOST_USER', 'noreply@longgfashion.com'))

        send_mail(
            subject=subject,
            message=plain_content,
            from_email=from_email,
            recipient_list=[recipient],
            html_message=html_content,
            fail_silently=False
        )

        logger.info(f"Confirmation email successfully sent to {recipient} for order {order_id}")
        return f"Email sent to {recipient}"
    except Exception as e:
        logger.error(f"Failed to send confirmation email for order {order_id}: {e}")
        return f"Error sending email: {e}"
