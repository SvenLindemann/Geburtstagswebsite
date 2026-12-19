"""Admin roles (V01): Lena/Sven = group "Gastgeber", "Eventmanager", "Fotograf"."""

HOSTS = "Gastgeber"
EVENT_MANAGER = "Eventmanager"
PHOTOGRAPHER = "Fotograf"


def in_group(user, name):
    return user.is_authenticated and user.groups.filter(name=name).exists()


def is_host(user):
    return user.is_authenticated and (user.is_superuser or in_group(user, HOSTS))


def is_event_manager(user):
    return in_group(user, EVENT_MANAGER)


def can_manage_guests(user):
    """Lena/Sven/Eventmanager. The photographer never sees general guest data (PD03)."""
    return user.is_authenticated and user.is_staff and (is_host(user) or is_event_manager(user))
