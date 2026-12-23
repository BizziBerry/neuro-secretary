from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("meetings", "0002_meeting_glossary"),
    ]

    operations = [
        migrations.AddField(
            model_name="meeting",
            name="language",
            field=models.CharField(default="ru", max_length=10, verbose_name="Язык записи"),
        ),
        migrations.AddField(
            model_name="meeting",
            name="protocol_language",
            field=models.CharField(default="ru", max_length=10, verbose_name="Язык протокола"),
        ),
    ]
