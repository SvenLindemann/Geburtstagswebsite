from django.contrib import admin

from apps.accounts.roles import can_manage_guests

from .models import InfoPage, Invitation, News


class ContentPermissionMixin:
    """V09: Lena/Sven/Eventmanager maintain content; the photographer has no general content rights."""

    def has_module_permission(self, request):
        return can_manage_guests(request.user) and super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        return can_manage_guests(request.user) and super().has_view_permission(request, obj)


@admin.register(News)
class NewsAdmin(ContentPermissionMixin, admin.ModelAdmin):
    list_display = ["title_de", "published_at", "is_published", "is_pinned"]
    list_editable = ["is_published", "is_pinned"]
    list_filter = ["is_published", "is_pinned"]


@admin.register(Invitation)
class InvitationAdmin(ContentPermissionMixin, admin.ModelAdmin):
    list_display = ["variant", "updated_at"]


@admin.register(InfoPage)
class InfoPageAdmin(ContentPermissionMixin, admin.ModelAdmin):
    list_display = ["section", "title_de", "hidden_for_local", "updated_at"]
