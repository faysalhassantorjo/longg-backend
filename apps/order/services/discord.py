"""Discord new-order notifications."""

import logging
import os

import requests
from django.core.exceptions import ObjectDoesNotExist

logger = logging.getLogger(__name__)


def _truncate_discord_text(value, limit=1024):
    """Keep a string within Discord's character limit."""
    value = str(value or "")
    if len(value) <= limit:
        return value
    return value[: limit - 3] + "..."


def send_order_to_discord_notification(order_id):
    """
    Send a new-order notification to Discord.
    Returns True if Discord accepts the request, otherwise False.
    """
    from apps.order.models import Order

    order = (
        Order.objects
        .filter(order_id=order_id)
        .first()
    )

    if not order:
        logger.warning("Order not found: %s", order_id)
        return False

    # Handle a missing reverse OneToOneField as well as a nullable FK.
    try:
        shipping = order.shipping_address
    except ObjectDoesNotExist:
        shipping = None

    if not shipping:
        logger.warning("Shipping address missing for order %s", order_id)
        return False

    webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        logger.error("DISCORD_WEBHOOK_URL is not configured")
        return False

    # This environment variable must be the complete order-specific URL.
    order_url = os.getenv(
        "ORDER_PREVIEW_URL",
        f"https://longgfashion.shop/order/preview/{order.order_id}",
    )

    # Build a safe, length-limited order-items field.
    item_lines = [
        (
            f"{item.product_name} x {item.quantity} - "
            f"TK. {item.item_total_price:.2f}"
        )
        for item in order.items.all()
    ]

    items_text = _truncate_discord_text(
        "\n".join(item_lines) if item_lines else "No items found."
    )

    customer_text = _truncate_discord_text(
        f"{shipping.name or 'N/A'}\n{shipping.phone or 'N/A'}"
    )

    address_text = _truncate_discord_text(
        f"{shipping.area or 'N/A'}, "
        f"{shipping.upazila or 'N/A'}, "
        f"{shipping.district or 'N/A'}"
    )

    embed = {
        "title": f"🛒 NEW ORDER — #{order.order_id}",
        "color": 5763719,
        "fields": [
            {
                "name": "Customer",
                "value": customer_text,
                "inline": True,
            },
            {
                "name": "Total Payable",
                "value": f"TK. {order.total_payable:.2f}",
                "inline": True,
            },
            {
                "name": "Payment",
                "value": order.get_payment_method_display(),
                "inline": True,
            },
            {
                "name": "Delivery Address",
                "value": address_text,
                "inline": False,
            },
            {
                "name": "Order Items",
                "value": items_text,
                "inline": False,
            },
        ],
        "footer": {
            "text": f"Order ID: {order.order_id}",
        },
    }

    payload = {
        "content": "🔔 **NEW ORDER RECEIVED!**",
        "embeds": [embed],
        "allowed_mentions": {"parse": []},
        "components": [
            {
                "type": 1,
                "components": [
                    {
                        "type": 2,
                        "style": 5,
                        "label": "View Order",
                        "url": order_url,
                    }
                ],
            }
        ],
    }

    try:
        response = requests.post(
            webhook_url,
            params={"with_components": "true"},
            json=payload,
            timeout=10,
        )
        response.raise_for_status()
        return True

    except requests.exceptions.RequestException as exc:
        # Avoid logging the webhook URL because it contains a secret token.
        status_code = getattr(
            getattr(exc, "response", None),
            "status_code",
            None,
        )
        logger.warning(
            "Discord notification failed for order %s "
            "(error=%s, status=%s)",
            order_id,
            type(exc).__name__,
            status_code,
        )
        return False
