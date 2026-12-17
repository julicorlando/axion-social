import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("inbox", "0002_autoreplyrule_conversation_autoreplylog_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(model_name="conversation", name="stage", field=models.CharField(
            choices=[("NOVO", "Novo"), ("ATENDIMENTO", "Em atendimento"), ("AGUARDANDO", "Aguardando"),
                     ("RESOLVIDO", "Resolvido")], default="NOVO", max_length=12)),
        migrations.AddField(model_name="conversation", name="assigned_to", field=models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
            related_name="assigned_conversations", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="conversation", name="label", field=models.CharField(blank=True, max_length=80)),
    ]
