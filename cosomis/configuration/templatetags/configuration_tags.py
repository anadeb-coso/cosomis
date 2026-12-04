from django import template

from configuration.access import can_configure

register = template.Library()


@register.filter(name='can_configure')
def can_configure_filter(user):
    """{% if user|can_configure %}: superuser or Configurator group (menu "Management and settings")."""
    return can_configure(user)
