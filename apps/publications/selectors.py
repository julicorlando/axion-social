from apps.companies.roles import APPROVER, CLIENT

from .models import Publication, PublicationStatus

RESTRICTED_ROLES = (APPROVER, CLIENT)


def approval_account_ids(request):
    """Contas do Instagram às quais o aprovador/cliente está restrito (``None`` = todas)."""
    m = getattr(request, "membership", None)
    if request.user.is_master or m is None or m.role not in RESTRICTED_ROLES:
        return None
    ids = list(m.approval_accounts.values_list("pk", flat=True))
    return ids or None


def restrict_to_accounts(request, qs):
    ids = approval_account_ids(request)
    return qs if ids is None else qs.filter(social_account_id__in=ids)


def can_approve_publication(request, pub):
    ids = approval_account_ids(request)
    return ids is None or pub.social_account_id in ids


def visible_publications(request):
    """Publicações que o usuário pode visualizar na empresa selecionada."""
    qs = Publication.objects.filter(company=request.company)
    m = request.membership
    if m and m.role == CLIENT and not request.user.is_master:
        # Clientes veem apenas conteúdos enviados para aprovação ou já aprovados/publicados
        qs = qs.exclude(status=PublicationStatus.RASCUNHO)
    return restrict_to_accounts(request, qs)
