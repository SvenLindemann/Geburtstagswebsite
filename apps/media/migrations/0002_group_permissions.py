from django.contrib.auth.management import create_permissions
from django.db import migrations


def grant(apps, schema_editor):
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    media = Permission.objects.filter(content_type__app_label="media")
    for name in ("Gastgeber", "Eventmanager"):
        group, _ = Group.objects.get_or_create(name=name)
        group.permissions.add(*media)
    # PD03: the photographer manages media and reports only – no settings (hashtag is general content, V09).
    photographer, _ = Group.objects.get_or_create(name="Fotograf")
    photographer.permissions.add(*media.exclude(content_type__model="gallerysettings"))
    guests = Permission.objects.filter(content_type__app_label="guests")
    for name in ("Gastgeber", "Eventmanager"):
        Group.objects.get(name=name).permissions.add(*guests)


class Migration(migrations.Migration):
    dependencies = [("media", "0001_initial"), ("guests", "0003_consenttext_consentevent_personalsettings_and_more")]
    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
