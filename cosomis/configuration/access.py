"""Access to "Management and settings": superusers and members of the Configurator group only."""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

CONFIGURATOR_GROUP = 'Configurator'


def can_configure(user):
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    cached = getattr(user, '_can_configure', None)
    if cached is None:
        cached = user.groups.filter(name=CONFIGURATOR_GROUP).exists()
        try:
            user._can_configure = cached
        except AttributeError:
            pass
    return cached


def configurator_required(view):
    """Login page for an anonymous visitor, 403 for a user who is neither superuser nor Configurator."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not can_configure(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper
