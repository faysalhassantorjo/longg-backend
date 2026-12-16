from django.db import migrations


def normalize_empty_strings(apps, schema_editor):
    """Convert NULL selected_size/customization_note to '' so the
    uniq_cart_item_line constraint treats 'no size'/'no note' consistently."""
    CartItem = apps.get_model('cart', 'CartItem')
    CartItem.objects.filter(selected_size__isnull=True).update(selected_size='')
    CartItem.objects.filter(customization_note__isnull=True).update(customization_note='')


class Migration(migrations.Migration):

    dependencies = [
        ('cart', '0002_cartitemaddon_price_at_addition_and_more'),
    ]

    operations = [
        migrations.RunPython(normalize_empty_strings, migrations.RunPython.noop),
    ]
