from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class LocalizedMixin:
    def localized(self, field, lang):
        if lang == "en":
            value = getattr(self, f"{field}_en", "")
            if value:
                return value
        return getattr(self, f"{field}_de", "")


class News(LocalizedMixin, models.Model):
    """H03/H05/H07: host news on the protected home page, newest first, pinnable."""

    title_de = models.CharField(_("Titel (DE)"), max_length=200)
    title_en = models.CharField(_("Titel (EN)"), max_length=200, blank=True)
    body_de = models.TextField(_("Inhalt (DE)"))
    body_en = models.TextField(_("Inhalt (EN)"), blank=True)
    published_at = models.DateTimeField(_("Veröffentlicht am"), default=timezone.now)
    is_published = models.BooleanField(_("Veröffentlicht"), default=False)
    is_pinned = models.BooleanField(_("Oben angeheftet"), default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_pinned", "-published_at"]
        verbose_name = _("News")
        verbose_name_plural = _("News")

    def __str__(self):
        return self.title_de

    @classmethod
    def visible(cls):
        return cls.objects.filter(is_published=True, published_at__lte=timezone.now())


class Invitation(LocalizedMixin, models.Model):
    """H02/H06/H09: the current invitation in two variants (regular / Kitzbühel local)."""

    variant = models.CharField(
        _("Fassung"),
        max_length=10,
        unique=True,
        choices=[("regular", _("Reguläre Einladung")), ("local", _("Kitzbüheler Fassung"))],
    )
    image_de = models.ImageField(_("Bild (DE)"), upload_to="invitations/", blank=True)
    image_en = models.ImageField(_("Bild (EN)"), upload_to="invitations/", blank=True)
    text_de = models.TextField(_("Text (DE)"), blank=True)
    text_en = models.TextField(_("Text (EN)"), blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Einladung")
        verbose_name_plural = _("Einladungen")

    def __str__(self):
        return self.get_variant_display()


class InfoPage(LocalizedMixin, models.Model):
    """Editable pages for navigation sections (Z04, V09)."""

    class Section(models.TextChoices):
        GUEST_INFO = "gaesteinfo", _("Gästeinformationen")
        ACCOMMODATION = "uebernachtung", _("Übernachtung")
        TRAVEL = "anreise", _("Anreise")
        ORGANISATION = "organisatorisches", _("Organisatorisches")

    section = models.CharField(_("Bereich"), max_length=20, choices=Section.choices, unique=True)
    title_de = models.CharField(_("Titel (DE)"), max_length=200)
    title_en = models.CharField(_("Titel (EN)"), max_length=200, blank=True)
    body_de = models.TextField(_("Inhalt (DE)"), blank=True)
    body_en = models.TextField(_("Inhalt (EN)"), blank=True)
    hidden_for_local = models.BooleanField(
        _("Für Kitzbüheler Fassung ausblenden"), default=False, help_text=_("z. B. Anreise/Übernachtung (H06/H09)")
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("Infoseite")
        verbose_name_plural = _("Infoseiten")

    def __str__(self):
        return self.get_section_display()
