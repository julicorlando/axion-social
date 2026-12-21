"""Dados iniciais idempotentes: planos, páginas jurídicas e empresa ApPlanner.

Não cria usuários nem senhas. Use `create_master` para o primeiro acesso.
"""

from decimal import Decimal

from django.core.management.base import BaseCommand

from apps.companies.models import Company
from apps.subscriptions.models import Plan
from apps.system_settings.legal_defaults import DELETION, PRIVACY, TERMS
from apps.system_settings.models import LegalPage


class Command(BaseCommand):
    help = "Cria dados iniciais (idempotente)."

    def handle(self, *args, **opts):
        plans = [
            ("Essencial", Decimal("79.90"), 1, 3, 60, 2048, 200),
            ("Profissional", Decimal("149.90"), 3, 6, 200, 10240, 1000),
            ("Agência", Decimal("399.90"), 15, 20, 1000, 51200, 5000),
            ("Interno", Decimal("0.00"), 10, 20, 2000, 51200, 5000),
        ]
        for name, price, acc, users, posts, storage, ai in plans:
            Plan.objects.get_or_create(name=name, defaults={
                "monthly_price": price, "max_social_accounts": acc, "max_users": users,
                "max_scheduled_posts": posts, "storage_mb": storage, "ai_monthly_credits": ai,
                "is_public": name != "Interno"})
        for slug, title, content in [("privacidade", "Política de privacidade", PRIVACY),
                                     ("termos", "Termos de uso", TERMS),
                                     ("exclusao-de-dados", "Instruções de exclusão de dados", DELETION)]:
            LegalPage.objects.get_or_create(slug=slug, defaults={"title": title, "content": content, "is_draft": False})
        company, created = Company.objects.get_or_create(slug="applanner", defaults={
            "trade_name": "ApPlanner", "segment": "Tecnologia / Aplicativo de agendamento",
            "website": "https://applanner.com.br", "timezone": "America/Recife",
            "plan": Plan.objects.get(name="Interno"),
        })
        from apps.artificial_intelligence.ollama import ensure_global_provider

        if ensure_global_provider():
            try:  # baixa o modelo em segundo plano (worker)
                from apps.artificial_intelligence.tasks import ensure_ollama_model

                ensure_ollama_model.delay()
            except Exception:  # noqa: BLE001 — o beat tenta de novo depois
                pass
        self.stdout.write(self.style.SUCCESS(
            "Dados iniciais prontos." + (" Empresa ApPlanner criada." if created else "")))
