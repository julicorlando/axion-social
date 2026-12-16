from django.core.management.base import BaseCommand

from apps.analytics.services import backfill_account, has_insights, sync_media
from apps.social_accounts.models import SocialAccount


class Command(BaseCommand):
    help = "Importa todas as publicações existentes e o histórico de métricas (até 30 dias) das contas conectadas."

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=30)

    def handle(self, *args, **opts):
        for acc in SocialAccount.objects.filter(status=SocialAccount.STATUS_CONNECTED):
            if has_insights(acc):
                n = backfill_account(acc, min(opts["dias"], 30))
                self.stdout.write(f"@{acc.username}: {n} dia(s) de métricas e publicações importadas.")
            else:
                n = sync_media(acc)
                self.stdout.write(f"@{acc.username}: {n} publicação(ões) importadas; sem permissão de métricas "
                                  "(reconecte a conta concedendo instagram_manage_insights).")
