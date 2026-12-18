from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="SalesLead", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField("criado em", auto_now_add=True)),
            ("updated_at", models.DateTimeField("atualizado em", auto_now=True)),
            ("name", models.CharField(max_length=100)),
            ("email", models.EmailField(max_length=254)),
            ("phone", models.CharField(max_length=24, blank=True)),
            ("instagram", models.CharField(max_length=30, blank=True)),
            ("status", models.CharField(max_length=12, default="novo")),
            ("device", models.CharField(max_length=60, blank=True)),
            ("visit", models.CharField(max_length=32, blank=True)),
        ]),
    ]
