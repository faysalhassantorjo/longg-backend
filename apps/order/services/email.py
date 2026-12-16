"""Order notification emails."""

import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)

ORDER_CONFIRMATION_TEMPLATE = 'order/email/order_confirmation.html'


def send_order_confirmation_email(order):
    """
    Send an HTML order confirmation email.
    Recipient: ShippingAddress.email first, then the user's account email.
    Returns True on success, False on failure or when there is no recipient.
    """
    shipping = getattr(order, 'shipping_address', None)

    recipient = None
    if shipping and shipping.email:
        recipient = shipping.email
    elif order.user and order.user.email:
        recipient = order.user.email

    if not recipient:
        logger.info(f"No recipient email for order {order.order_id}, skipping email.")
        return False

    context = {
        'order': order,
        'items': order.items.all(),
        'shipping': shipping,
    }

    subject = f"Order Confirmation #{order.order_id} - Longg Fashion"
    from_email = (
        getattr(settings, 'DEFAULT_FROM_EMAIL', None)
        or getattr(settings, 'EMAIL_HOST_USER', None)
        or 'noreply@longgfashion.com'
    )
    text_body = (
        f"Hi {shipping.name if shipping else 'Customer'},\n\n"
        f"Thank you for your order #{order.order_id} at Longg Fashion!\n"
        f"Total Payable: {order.total_payable_amount} ৳\n"
        f"Payment Method: {order.get_payment_method_display()}\n\n"
        f"We will process your order soon!"
    )

    try:
        html_body = render_to_string(ORDER_CONFIRMATION_TEMPLATE, context)
    except Exception as e:
        logger.error(f"[Email Error] Failed to render template for order {order.order_id}: {e}")
        return False

    msg = EmailMultiAlternatives(subject, text_body, from_email, [recipient])
    msg.attach_alternative(html_body, "text/html")

    try:
        msg.send()
        logger.info(f"Confirmation email sent to {recipient} for order {order.order_id}")
        return True
    except Exception as e:
        logger.error(f"[Email Error] Order {order.order_id}: {e}", exc_info=True)
        return False
