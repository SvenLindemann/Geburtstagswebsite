from django.db import migrations

PAGES = [
    ("gaesteinfo", "Gästeinformationen", "Guest information", False),
    ("uebernachtung", "Übernachtung", "Accommodation", True),
    ("anreise", "Anreise", "Getting there", True),
    ("organisatorisches", "Organisatorisches", "Practical information", False),
]


def seed(apps, schema_editor):
    InfoPage = apps.get_model("content", "InfoPage")
    for section, de, en, hide in PAGES:
        InfoPage.objects.get_or_create(
            section=section,
            defaults={"title_de": de, "title_en": en, "hidden_for_local": hide,
                      "body_de": "Details folgen in Kürze.", "body_en": "Details will follow soon."},
        )
    Invitation = apps.get_model("content", "Invitation")
    for variant in ("regular", "local"):
        Invitation.objects.get_or_create(variant=variant)


class Migration(migrations.Migration):
    dependencies = [("content", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
