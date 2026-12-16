from .models import Company, Membership

SESSION_KEY = "current_company_id"


class CurrentCompanyMiddleware:
    """Define request.company e request.membership para o usuário logado.

    O isolamento entre empresas parte daqui: toda consulta de dados de
    negócio deve ser filtrada por request.company.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.company = None
        request.membership = None
        request.user_companies = []
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            self._resolve(request, user)
        return self.get_response(request)

    def _resolve(self, request, user):
        memberships = list(
            Membership.objects.filter(user=user, is_active=True).select_related("company", "company__plan")
        )
        by_company = {m.company_id: m for m in memberships}
        if user.is_master:
            companies = list(Company.objects.select_related("plan").order_by("trade_name"))
        else:
            companies = [m.company for m in memberships]
        request.user_companies = companies

        company_id = request.session.get(SESSION_KEY)
        company = next((c for c in companies if c.id == company_id), None)
        if company is None and companies:
            company = companies[0]
            request.session[SESSION_KEY] = company.id
        request.company = company
        request.membership = by_company.get(company.id) if company else None
