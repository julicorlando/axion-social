import uuid
from decimal import Decimal

from django.db import models

from apps.core.models import TimeStampedModel


class Plan(TimeStampedModel):
    name = models.CharField("nome", max_length=80, unique=True)
    description = models.TextField("descrição", blank=True)
    monthly_price = models.DecimalField("preço mensal (R$)", max_digits=10, decimal_places=2,
                                        default=Decimal("0.00"))
    max_social_accounts = models.PositiveIntegerField("redes sociais", default=1)
    max_users = models.PositiveIntegerField("usuários", default=3)
    max_scheduled_posts = models.PositiveIntegerField("publicações agendadas por mês", default=60)
    storage_mb = models.PositiveIntegerField("armazenamento (MB)", default=2048)
    ai_monthly_credits = models.PositiveIntegerField("créditos de IA por mês", default=200)
    features = models.JSONField("recursos liberados", default=list, blank=True)
    is_active = models.BooleanField("ativo", default=True)
    is_public = models.BooleanField("visível para venda", default=True)

    class Meta:
        ordering = ["monthly_price"]
        verbose_name = "plano"

    def __str__(self):
        return self.name


class Subscription(TimeStampedModel):
    STATUS = [("ATIVA", "Ativa"), ("PENDENTE", "Pagamento pendente"), ("ATRASADA", "Atrasada"),
              ("CANCELADA", "Cancelada")]
    company = models.ForeignKey("companies.Company", on_delete=models.CASCADE, related_name="subscriptions")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=10, choices=STATUS, default="ATIVA")
    price = models.DecimalField("valor (R$)", max_digits=10, decimal_places=2)
    started_at = models.DateField("início")
    current_period_end = models.DateField("fim do período")
    canceled_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "assinatura"


class Invoice(TimeStampedModel):
    STATUS = [("ABERTA", "Em aberto"), ("PAGA", "Paga"), ("VENCIDA", "Vencida"), ("CANCELADA", "Cancelada")]
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name="invoices")
    amount = models.DecimalField("valor (R$)", max_digits=10, decimal_places=2)
    due_date = models.DateField("vencimento")
    paid_at = models.DateField("pago em", null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default="ABERTA")
    reference = models.CharField("referência", max_length=40, blank=True)

    class Meta:
        ordering = ["-due_date"]
        verbose_name = "fatura"



class BillingDetails(models.Model):
    invoice = models.OneToOneField(Invoice, on_delete=models.CASCADE, related_name="billing")
    boleto = models.BinaryField(blank=True, default=bytes)
    checkout_url = models.URLField(max_length=1024, blank=True)
    checkout_until = models.DateTimeField(null=True)
    payment_id = models.CharField(max_length=64, unique=True, null=True)
    method = models.CharField(max_length=40, blank=True)


class SocialPause(models.Model):
    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="social_pause")


class LinkPause(models.Model):
    profile = models.OneToOneField("links.LinkProfile", on_delete=models.CASCADE, related_name="link_pause")


class PixCharge(models.Model):
    key = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    invoice = models.ForeignKey(Invoice, null=True, on_delete=models.CASCADE)
    profile = models.ForeignKey("links.LinkProfile", null=True, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    expires = models.DateTimeField()
    payment_id = models.CharField(max_length=64, null=True, unique=True)
    code = models.TextField(blank=True)
    paid = models.BooleanField(default=False)
