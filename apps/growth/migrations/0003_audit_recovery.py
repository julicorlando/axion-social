from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("growth", "0002_profileaudit")]
    operations = [
        migrations.AddField("profileaudit", "audit_attempts", models.PositiveSmallIntegerField(default=0)),
        migrations.AddField("profileaudit", "audit_started", models.DateTimeField(null=True, blank=True)),
    ]
