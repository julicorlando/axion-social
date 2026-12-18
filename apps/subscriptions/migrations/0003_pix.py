import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("subscriptions", "0002_billing_pauses")]
    operations = [
        migrations.CreateModel(name="PixCharge", fields=[
            ("key", models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False, serialize=False)),
            ("invoice", models.ForeignKey(to="subscriptions.invoice", null=True, on_delete=models.CASCADE)),
            ("profile", models.ForeignKey(to="links.linkprofile", null=True, on_delete=models.CASCADE)),
            ("amount", models.DecimalField(max_digits=10, decimal_places=2)),
            ("expires", models.DateTimeField()),
            ("payment_id", models.CharField(max_length=64, null=True, unique=True)),
            ("code", models.TextField(blank=True)),
            ("paid", models.BooleanField(default=False)),
        ]),
    ]
