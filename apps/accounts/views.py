from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import services
from .forms import EmailAuthenticationForm, RegistrationForm, ResendVerificationForm
from .models import User


def register(request):
    if request.user.is_authenticated:
        return redirect("portal:home")
    if request.method == "POST":
        form = RegistrationForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            if User.objects.filter(email=data["email"]).exists():
                services.send_existing_account_email(request, data["email"], data["language"])
            else:
                user = User.objects.create_user(
                    email=data["email"],
                    password=data["password1"],
                    first_name=data["first_name"].strip(),
                    last_name=data["last_name"].strip(),
                    language=data["language"],
                )
                services.send_verification_email(request, user)
            # Same response in both cases: no account enumeration.
            return render(request, "accounts/register_done.html", {"email": data["email"]})
    else:
        form = RegistrationForm(initial={"language": translation.get_language() or "de"})
    return render(request, "accounts/register.html", {"form": form})


def verify(request, token):
    user = services.read_verification_token(token)
    if user is None:
        return render(request, "accounts/verify_invalid.html", status=400)
    user = services.confirm_email(user)
    return render(request, "accounts/verify_done.html", {"verified_user": user})


def resend_verification(request):
    form = ResendVerificationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.filter(email=form.cleaned_data["email"].strip().lower(), email_verified_at__isnull=True).first()
        if user:
            services.send_verification_email(request, user)
        messages.info(request, _("Falls ein unbestätigtes Konto existiert, haben wir eine neue E-Mail gesendet."))
        return redirect("accounts:login")
    return render(request, "accounts/resend.html", {"form": form})


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True


@login_required
def status(request):
    """Shown when logged in but not (yet) allowed to see event details."""
    if request.user.has_event_access or request.user.is_staff:
        return redirect("portal:home")
    return render(request, "accounts/status.html")


@require_POST
def set_language(request):
    lang = request.POST.get("language")
    if lang not in dict(User.Language.choices):
        lang = "de"
    if request.user.is_authenticated:
        request.user.language = lang
        request.user.save(update_fields=["language"])
        person = request.user.person
        if person is not None:
            person.language = lang
            person.save(update_fields=["language"])
    translation.activate(lang)
    next_url = request.POST.get("next") or "/"
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/"
    response = redirect(next_url)
    from django.conf import settings

    response.set_cookie(settings.LANGUAGE_COOKIE_NAME, lang, samesite="Lax")
    return response


password_reset = auth_views.PasswordResetView.as_view(
    template_name="accounts/password_reset.html",
    email_template_name="accounts/email/reset_body.txt",
    subject_template_name="accounts/email/reset_subject.txt",
    success_url=reverse_lazy("accounts:password_reset_done"),
)
password_reset_done = auth_views.PasswordResetDoneView.as_view(template_name="accounts/password_reset_done.html")
password_reset_confirm = auth_views.PasswordResetConfirmView.as_view(
    template_name="accounts/password_reset_confirm.html", success_url=reverse_lazy("accounts:password_reset_complete")
)
password_reset_complete = auth_views.PasswordResetCompleteView.as_view(
    template_name="accounts/password_reset_complete.html"
)
password_change = login_required(
    auth_views.PasswordChangeView.as_view(
        template_name="accounts/password_change.html", success_url=reverse_lazy("accounts:password_change_done")
    )
)
password_change_done = login_required(
    auth_views.PasswordChangeDoneView.as_view(template_name="accounts/password_change_done.html")
)
