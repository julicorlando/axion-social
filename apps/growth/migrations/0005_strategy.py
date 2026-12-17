import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("growth", "0004_audit_queue"), ("social_accounts", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="MonthlyGoal",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("month", models.DateField()),
                ("followers_target", models.PositiveIntegerField(default=0)),
                ("posts_target", models.PositiveIntegerField(default=0)),
                ("social_account", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                    related_name="monthly_goals", to="social_accounts.socialaccount")),
            ],
            options={"unique_together": {("social_account", "month")}},
        ),
        migrations.CreateModel(
            name="ProfileOpportunity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("stage", models.CharField(choices=[("NOVO", "Novo"), ("PROPOSTA", "Proposta"),
                    ("NEGOCIACAO", "Negociação"), ("GANHO", "Ganho"), ("PERDIDO", "Perdido")],
                    default="NOVO", max_length=12)),
                ("proposal", models.TextField(blank=True, max_length=5000)),
                ("value", models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("audit", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                    related_name="opportunity", to="growth.profileaudit")),
            ],
        ),
    ]
