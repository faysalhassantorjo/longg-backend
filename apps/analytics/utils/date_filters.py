"""
Date filtering utilities for analytics.
Provides reusable date range calculations for all analytics views.
"""

from datetime import datetime, timedelta, date
from dateutil.relativedelta import relativedelta
from django.utils import timezone
from django.core.exceptions import ValidationError


class DateRange:
    """Represents a date range with inclusive/exclusive boundaries."""

    RANGE_CHOICES = [
        ('today', 'Today'),
        ('yesterday', 'Yesterday'),
        ('last_7_days', 'Last 7 Days'),
        ('last_30_days', 'Last 30 Days'),
        ('this_month', 'This Month'),
        ('last_month', 'Last Month'),
        ('this_year', 'This Year'),
        ('all_time', 'All Time'),
        ('custom', 'Custom Range'),
    ]

    def __init__(self, range_type='this_month', start_date=None, end_date=None):
        self.range_type = range_type
        self.start_date = start_date
        self.end_date = end_date
        self.start_dt = None
        self.end_dt = None
        self._calculate_dates()

    def _calculate_dates(self):
        """Calculate start and end datetime based on range type."""
        now = timezone.now()
        today = now.date()

        if self.range_type == 'today':
            self.start_dt = timezone.make_aware(datetime.combine(today, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(today, datetime.max.time()))

        elif self.range_type == 'yesterday':
            yesterday = today - timedelta(days=1)
            self.start_dt = timezone.make_aware(datetime.combine(yesterday, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(yesterday, datetime.max.time()))

        elif self.range_type == 'last_7_days':
            start = today - timedelta(days=6)
            self.start_dt = timezone.make_aware(datetime.combine(start, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(today, datetime.max.time()))

        elif self.range_type == 'last_30_days':
            start = today - timedelta(days=29)
            self.start_dt = timezone.make_aware(datetime.combine(start, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(today, datetime.max.time()))

        elif self.range_type == 'this_month':
            start = today.replace(day=1)
            self.start_dt = timezone.make_aware(datetime.combine(start, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(today, datetime.max.time()))

        elif self.range_type == 'last_month':
            last_month = today - relativedelta(months=1)
            start = last_month.replace(day=1)
            end = (today.replace(day=1) - timedelta(days=1))
            self.start_dt = timezone.make_aware(datetime.combine(start, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(end, datetime.max.time()))

        elif self.range_type == 'this_year':
            start = today.replace(month=1, day=1)
            self.start_dt = timezone.make_aware(datetime.combine(start, datetime.min.time()))
            self.end_dt = timezone.make_aware(datetime.combine(today, datetime.max.time()))

        elif self.range_type == 'all_time':
            self.start_dt = None
            self.end_dt = None

        elif self.range_type == 'custom':
            if self.start_date and self.end_date:
                try:
                    start = datetime.strptime(self.start_date, '%Y-%m-%d').date()
                    end = datetime.strptime(self.end_date, '%Y-%m-%d').date()
                    self.start_dt = timezone.make_aware(datetime.combine(start, datetime.min.time()))
                    self.end_dt = timezone.make_aware(datetime.combine(end, datetime.max.time()))

                    if self.start_dt > self.end_dt:
                        raise ValidationError("Start date must be before end date")
                except ValueError as e:
                    raise ValidationError(f"Invalid date format: {e}")
            else:
                raise ValidationError("Custom range requires both start_date and end_date")

    def get_filter_kwargs(self, field_name='created_at'):
        """
        Get Django ORM filter kwargs for this date range.
        Returns dict suitable for .filter(**kwargs)
        """
        if not self.start_dt and not self.end_dt:
            return {}

        kwargs = {}
        if self.start_dt:
            kwargs[f'{field_name}__gte'] = self.start_dt
        if self.end_dt:
            kwargs[f'{field_name}__lte'] = self.end_dt

        return kwargs

    def get_date_filter_kwargs(self, field_name='date'):
        """
        Get filter kwargs for DateField models.
        Returns dict suitable for .filter(**kwargs) with date objects.
        """
        if not self.start_dt and not self.end_dt:
            return {}

        kwargs = {}
        if self.start_dt:
            kwargs[f'{field_name}__gte'] = self.start_dt.date()
        if self.end_dt:
            kwargs[f'{field_name}__lte'] = self.end_dt.date()

        return kwargs

    def get_display_value(self):
        """Get human-readable display string for this date range."""
        if self.range_type == 'custom' and self.start_date and self.end_date:
            return f"{self.start_date} to {self.end_date}"

        display_map = {
            'today': 'Today',
            'yesterday': 'Yesterday',
            'last_7_days': 'Last 7 Days',
            'last_30_days': 'Last 30 Days',
            'this_month': 'This Month',
            'last_month': 'Last Month',
            'this_year': 'This Year',
            'all_time': 'All Time',
        }
        return display_map.get(self.range_type, 'Unknown')

    def get_previous_period(self):
        """
        Get the equivalent previous period for comparison.
        Returns new DateRange instance.
        """
        now = timezone.now()
        today = now.date()

        if self.range_type == 'today':
            return DateRange('yesterday')
        elif self.range_type == 'yesterday':
            return DateRange('custom', 
                           start_date=(today - timedelta(days=2)).strftime('%Y-%m-%d'),
                           end_date=(today - timedelta(days=1)).strftime('%Y-%m-%d'))
        elif self.range_type == 'last_7_days':
            start = today - timedelta(days=13)
            end = today - timedelta(days=7)
            return DateRange('custom',
                           start_date=start.strftime('%Y-%m-%d'),
                           end_date=end.strftime('%Y-%m-%d'))
        elif self.range_type == 'last_30_days':
            start = today - timedelta(days=59)
            end = today - timedelta(days=30)
            return DateRange('custom',
                           start_date=start.strftime('%Y-%m-%d'),
                           end_date=end.strftime('%Y-%m-%d'))
        elif self.range_type == 'this_month':
            last_month = today - relativedelta(months=1)
            start = last_month.replace(day=1)
            end = (today.replace(day=1) - timedelta(days=1))
            return DateRange('custom',
                           start_date=start.strftime('%Y-%m-%d'),
                           end_date=end.strftime('%Y-%m-%d'))
        elif self.range_type == 'last_month':
            prev_month = today - relativedelta(months=2)
            start = prev_month.replace(day=1)
            end = (last_month.replace(day=1) - timedelta(days=1))
            return DateRange('custom',
                           start_date=start.strftime('%Y-%m-%d'),
                           end_date=end.strftime('%Y-%m-%d'))
        elif self.range_type == 'this_year':
            start = today.replace(year=today.year - 1, month=1, day=1)
            end = today.replace(year=today.year - 1, month=12, day=31)
            return DateRange('custom',
                           start_date=start.strftime('%Y-%m-%d'),
                           end_date=end.strftime('%Y-%m-%d'))
        else:
            return None

    def is_valid(self):
        """Check if the date range is valid."""
        try:
            self._calculate_dates()
            return True
        except ValidationError:
            return False


def get_date_range_from_request(request):
    """
    Extract date range from request GET parameters.
    Returns DateRange instance.
    """
    range_type = request.GET.get('date_range') or request.GET.get('range', 'this_month')
    alias_map = {
        'all': 'all_time',
        'this_week': 'last_7_days',
        'prev_week': 'last_7_days',
        'prev_month': 'last_month',
    }
    range_type = alias_map.get(range_type, range_type)

    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    return DateRange(range_type, start_date, end_date)
