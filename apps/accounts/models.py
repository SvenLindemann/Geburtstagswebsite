from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("E-Mail ist erforderlich")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("email_verified_at", timezone.now())
        extra.setdefault("access_status", User.AccessStatus.APPROVED)
        return self._create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    """Login account (TK07). Separate from the guest Person record.

    The e-mail address is the username (Z06) and must be unique (Z10).
    E-mail verification and guest approval are tracked separately (Z09);
    both are required for access to protected event details.
    """

    class AccessStatus(models.TextChoices):
        PENDING = "pending", _("Prüfung ausstehend")
        APPROVED = "approved", _("Freigeschaltet")
        REJECTED = "rejected", _("Abgelehnt")
        BLOCKED = "blocked", _("Gesperrt")

    class Language(models.TextChoices):
        DE = "de", "Deutsch"
        EN = "en", "English"

    email = models.EmailField(_("Login-E-Mail"), unique=True)
    first_name = models.CharField(_("Vorname (bei Registrierung)"), max_length=100, blank=True)
    last_name = models.CharField(_("Nachname (bei Registrierung)"), max_length=100, blank=True)
    language = models.CharField(_("Sprache"), max_length=2, choices=Language.choices, default=Language.DE)
    email_verified_at = models.DateTimeField(_("E-Mail bestätigt am"), null=True, blank=True)
    access_status = models.CharField(
        _("Registrierungsstatus"), max_length=10, choices=AccessStatus.choices, default=AccessStatus.PENDING
    )
    access_decided_at = models.DateTimeField(_("Entschieden am"), null=True, blank=True)
    access_decided_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+", verbose_name=_("Entschieden von")
    )
    auto_approved = models.BooleanField(_("Automatisch freigeschaltet"), default=False)
    review_note = models.CharField(_("Prüfhinweis"), max_length=255, blank=True)
    person = models.OneToOneField(
        "guests.Person",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="account",
        verbose_name=_("Zugeordnete Person"),
    )
    is_active = models.BooleanField(_("Aktiv"), default=True)
    is_staff = models.BooleanField(_("Adminzugang"), default=False)
    date_joined = models.DateTimeField(_("Registriert am"), default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name = _("Konto")
        verbose_name_plural = _("Konten")

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    @property
    def email_verified(self):
        return self.email_verified_at is not None

    @property
    def has_event_access(self):
        """Z09/Z07: both verified e-mail and approval are required."""
        return (
            self.is_active
            and self.email_verified
            and self.access_status == self.AccessStatus.APPROVED
            and self.person_id is not None
        )

    def get_full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def get_short_name(self):
        return self.first_name
