from django.conf import settings
from django.db import migrations, models


def key():
    return ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"))


class Migration(migrations.Migration):
    dependencies = [
        ("subscriptions", "0001_initial"),
        ("links", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(name="BillingDetails", fields=[
            key(),
            ("invoice", models.OneToOneField(to="subscriptions.invoice", on_delete=models.CASCADE, related_name="billing")),
            ("boleto", models.BinaryField(blank=True, default=bytes)),
            ("checkout_url", models.URLField(max_length=1024, blank=True)),
            ("checkout_until", models.DateTimeField(null=True)),
            ("payment_id", models.CharField(max_length=64, unique=True, null=True)),
            ("method", models.CharField(max_length=40, blank=True)),
        ]),
        migrations.CreateModel(name="SocialPause", fields=[
            key(), ("user", models.OneToOneField(to=settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                                related_name="social_pause")),
        ]),
        migrations.CreateModel(name="LinkPause", fields=[
            key(), ("profile", models.OneToOneField(to="links.linkprofile", on_delete=models.CASCADE,
                                                   related_name="link_pause")),
        ]),
    ]
