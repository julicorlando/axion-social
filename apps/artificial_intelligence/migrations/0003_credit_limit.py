from django.db import migrations, models


def exempt_master(apps, schema_editor):
    usage = apps.get_model("artificial_intelligence", "AIUsage")
    usage.objects.using(schema_editor.connection.alias).filter(user__is_master=True).update(counts_for_quota=False)


class Migration(migrations.Migration):
    dependencies = [("artificial_intelligence", "0002_initial")]
    operations = [
        migrations.AddField(model_name="aiusage", name="counts_for_quota", field=models.BooleanField(default=True)),
        migrations.CreateModel(name="CreditLimit", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("monthly", models.PositiveIntegerField()),
            ("membership", models.OneToOneField(to="companies.membership", on_delete=models.CASCADE,
                                                related_name="credit_limit")),
        ]),
        migrations.RunPython(exempt_master, migrations.RunPython.noop),
    ]
