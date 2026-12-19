import datetime

from django.contrib.auth.management import create_permissions
from django.db import migrations

EVENTS = [
    dict(
        code="EV_FRI", sort_order=1, date=datetime.date(2027, 4, 30), start_time=datetime.time(18, 0),
        title_de="Auftakt im Mocking", title_en="Kick-off at Mocking", location_name="Mocking",
        description_de="Auftakt des Geburtstagswochenendes.",
        description_en="Kick-off of the birthday weekend.",
        has_food=True,
    ),
    dict(
        code="EV_SAT_DAY", sort_order=2, date=datetime.date(2027, 5, 1), start_time=datetime.time(14, 0),
        end_time=datetime.time(21, 30), title_de="Dayparty auf der Rosi", title_en="Day party at Rosi",
        location_name="Rosi", description_de="Dayparty mit Jause, Kuchen und Abendessen.",
        description_en="Day party with snacks, cake and dinner.",
        has_food=True,
    ),
    dict(
        code="EV_SAT_NIGHT", sort_order=3, date=datetime.date(2027, 5, 1), start_time=datetime.time(22, 0),
        start_is_approximate=True, title_de="Party im Jimmys", title_en="Party at Jimmys", location_name="Jimmys",
        description_de="DJ und Tanz, Mitternachtssnack und inkludierte Getränke. Ende offen.",
        description_en="DJ and dancing, midnight snack and drinks included. Open end.",
        has_food=True,
    ),
    dict(
        code="EV_SUN", sort_order=4, date=datetime.date(2027, 5, 2), start_time=datetime.time(10, 30),
        start_is_approximate=True, end_time=datetime.time(14, 0), end_is_approximate=True,
        title_de="Brunch im Kitzhof", title_en="Brunch at Kitzhof", location_name="Kitzhof",
        description_de="Gemeinsamer Brunch, danach individuelle Abreise.",
        description_en="Brunch together, then everyone heads home.",
        has_food=True,
    ),
]

GROUP_PERMS = {
    "Gastgeber": [("accounts", None), ("guests", None), ("content", None), ("auth", "view_group")],
    "Eventmanager": [("guests", None), ("content", None), ("accounts", "view_user")],
    "Fotograf": [],
}


def seed(apps, schema_editor):
    Event = apps.get_model("guests", "Event")
    for e in EVENTS:
        Event.objects.update_or_create(code=e["code"], defaults=e)

    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for name, specs in GROUP_PERMS.items():
        group, _ = Group.objects.get_or_create(name=name)
        perms = []
        for app_label, codename in specs:
            qs = Permission.objects.filter(content_type__app_label=app_label)
            if codename:
                qs = qs.filter(codename=codename)
            perms += list(qs)
        group.permissions.set(perms)


class Migration(migrations.Migration):
    dependencies = [
        ("guests", "0001_initial"),
        ("accounts", "0002_initial"),
        ("content", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
