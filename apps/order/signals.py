from django.db.models.signals import pre_save
from django.dispatch import receiver
from .models import Order
from .utils import send_order_confirmation_email


@receiver(pre_save, sender=Order)
def order_status_changed(sender, instance, **kwargs):
    """Fire confirmation email when status changes TO 'confirmed'."""
    if not instance.uuid:
        return  # New order, not an update

    try:
        previous = Order.objects.get(uuid=instance.uuid)
    except Order.DoesNotExist:
        return

    if previous.status != 'confirmed' and instance.status == 'confirmed':
        send_order_confirmation_email(instance)