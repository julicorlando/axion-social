from apps.companies.roles import CLIENT

from .models import Publication, PublicationStatus


def visible_publications(request):
    """Publicações que o usuário pode visualizar na empresa selecionada."""
    qs = Publication.objects.filter(company=request.company)
    m = request.membership
    if m and m.role == CLIENT and not request.user.is_master:
        # Clientes veem apenas conteúdos enviados para aprovação ou já aprovados/publicados
        qs = qs.exclude(status=PublicationStatus.RASCUNHO)
    return qs
