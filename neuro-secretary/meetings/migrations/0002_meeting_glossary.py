from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("meetings", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="meeting",
            name="glossary",
            field=models.TextField(blank=True, verbose_name="Имена и термины"),
        ),
    ]
