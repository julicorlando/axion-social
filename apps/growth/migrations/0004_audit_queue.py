from django.db import migrations, models
from django.db.models.functions import Lower
from django.utils import timezone


def prepare(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    audits = apps.get_model("growth", "ProfileAudit").objects
    audits.update(queued_at=models.F("created_at"))
    seen = set()
    now = timezone.now()
    for a in audits.filter(status="PROCESSANDO").order_by(models.F("score").desc(nulls_last=True), "created_at", "pk"):
        key = (a.company_id, a.username.lower())
        if key in seen:
            audits.filter(pk=a.pk).update(status="CANCELADA", finished_at=now, audit_started=None)
        else:
            audits.filter(pk=a.pk).update(audit_started=None, audit_attempts=0, finished_at=None,
                                          queued_at=now, error="", ai_error="")
            seen.add(key)
    apps.get_model("growth", "AuditSlot").objects.create(pk=1)


class Migration(migrations.Migration):
    dependencies = [("growth", "0003_audit_recovery")]
    operations = [
        migrations.CreateModel(name="AuditSlot", fields=[
            ("id", models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
            ("owner", models.CharField(blank=True, max_length=64)),
            ("expires", models.DateTimeField(null=True)),
        ]),
        migrations.AddField("profileaudit", "queued_at", models.DateTimeField(default=timezone.now)),
        migrations.AddField("profileaudit", "elapsed_seconds", models.PositiveIntegerField(default=0)),
        migrations.RunPython(prepare, migrations.RunPython.noop),
        migrations.AddConstraint("profileaudit", models.UniqueConstraint(
            Lower("username"), "company", condition=models.Q(status__in=["PROCESSANDO", "PAUSADA"]),
            name="growth_one_open_handle")),
    ]
