from django.utils import timezone

from apps.accounts.models import User
from apps.guests.models import Event, Person


def make_guest(email="anna@example.com", first="Anna", last="Muster", **person_kw):
    person = Person.objects.create(first_name=first, last_name=last, contact_email=email, invited=True, **person_kw)
    user = User.objects.create_user(
        email=email, password="Sehr-sicheres-Passwort-1", first_name=first, last_name=last,
        email_verified_at=timezone.now(), access_status=User.AccessStatus.APPROVED, person=person,
    )
    return user, person


def full_yes_data(person, **overrides):
    data = {
        "first_name": person.first_name, "last_name": person.last_name,
        "overall_answer": "yes", "contact_email": person.contact_email or "x@example.com", "phone": "+43 660 000000",
        "language": "de", "diet": "all", "diet_note": "", "allergy_status": "none", "allergy_text": "",
        "overnight": "no", "has_car": "no", "parking_needed": "",
        "street": "", "house_number": "", "postal_code": "", "city": "", "country": "", "birth_date": "",
        "events": {e.code: "yes" for e in Event.objects.all()},
    }
    data.update(overrides)
    return data


def form_post(data, version, action="submit"):
    post = {k: v for k, v in data.items() if k != "events"}
    for code, ans in data["events"].items():
        if ans in ("yes", "no"):
            post[f"event_{code}"] = ans
    post["version"] = version
    post["action"] = action
    return post
