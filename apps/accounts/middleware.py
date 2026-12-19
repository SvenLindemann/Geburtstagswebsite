from django.utils import translation


class UserLanguageMiddleware:
    """Use the stored language of a logged-in guest (PD23), else Django's default negotiation."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.language:
            translation.activate(user.language)
            request.LANGUAGE_CODE = user.language
        response = self.get_response(request)
        return response
