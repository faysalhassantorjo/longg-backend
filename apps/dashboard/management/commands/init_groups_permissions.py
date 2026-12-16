from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType


class Command(BaseCommand):
    help = 'Initialize default groups and permissions for the system using Django built-in models'

    def handle(self, *args, **options):
        self.stdout.write('Initializing groups and permissions...')

        # Get or create content type for dashboard app
        content_type, _ = ContentType.objects.get_or_create(
            app_label='dashboard',
            model='permission'
        )

        # Create permissions
        permissions_data = [
            # Order permissions
            ('View Orders', 'view_orders'),
            ('Update Order Status', 'update_order_status'),
            ('Cancel Orders', 'cancel_orders'),

            # Product permissions
            ('Create Product', 'create_product'),
            ('Update Product', 'update_product'),
            ('Delete Product', 'delete_product'),
            ('View Products', 'view_products'),

            # Category & Collection permissions
            ('Manage Categories', 'manage_categories'),
            ('Manage Collections', 'manage_collections'),

            # Analytics permissions
            ('View Analytics', 'view_analytics'),

            # Group management permissions
            ('Manage Groups', 'manage_groups'),
            ('Assign Groups', 'assign_groups'),

            # User management
            ('Manage Users', 'manage_users'),
        ]

        created_permissions = []
        for name, codename in permissions_data:
            permission, created = Permission.objects.get_or_create(
                content_type=content_type,
                codename=codename,
                defaults={
                    'name': name
                }
            )
            if created:
                created_permissions.append(permission.name)
                self.stdout.write(self.style.SUCCESS(f'Created permission: {name}'))
            else:
                self.stdout.write(self.style.WARNING(f'Permission already exists: {name}'))

        # Create groups
        groups_data = [
            {
                'name': 'MODERATOR',
                'permissions': ['view_orders', 'update_order_status', 'view_analytics', 'view_products']
            },
            {
                'name': 'ADMIN',
                'permissions': [
                    'view_orders', 'update_order_status', 'cancel_orders',
                    'create_product', 'update_product', 'delete_product', 'view_products',
                    'manage_categories', 'manage_collections',
                    'view_analytics'
                ]
            },
            {
                'name': 'SUPERADMIN',
                'permissions': [
                    'view_orders', 'update_order_status', 'cancel_orders',
                    'create_product', 'update_product', 'delete_product', 'view_products',
                    'manage_categories', 'manage_collections',
                    'view_analytics',
                    'manage_groups', 'assign_groups', 'manage_users'
                ]
            }
        ]

        for group_data in groups_data:
            group, created = Group.objects.get_or_create(
                name=group_data['name']
            )

            if created:
                self.stdout.write(self.style.SUCCESS(f'Created group: {group.name}'))
            else:
                self.stdout.write(self.style.WARNING(f'Group already exists: {group.name}'))

            # Assign permissions to group
            permission_objects = Permission.objects.filter(
                content_type=content_type,
                codename__in=group_data['permissions']
            )
            group.permissions.set(permission_objects)

            self.stdout.write(
                self.style.SUCCESS(
                    f'Assigned {permission_objects.count()} permissions to {group.name}'
                )
            )

        self.stdout.write(self.style.SUCCESS('\nGroups and permissions initialized successfully!'))
