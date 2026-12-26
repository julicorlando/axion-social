"""Menu lateral exibido conforme as permissões do usuário.

A visibilidade aqui é apenas conveniência: cada view valida a permissão
no backend.
"""

from django.urls import NoReverseMatch, reverse

from apps.companies.roles import user_can

# (rótulo, nome da URL, ícone lucide, capacidade | "master" | None)
MENU = [
    ("Visão geral", [
        ("Dashboard", "dashboard:home", "layout-dashboard", None),
        ("Minha empresa", "companies:mine", "building-2", None),
        ("Notificações", "notifications:list", "bell", None),
    ]),
    ("Time de marketing", [
        ("Painel do time", "team:home", "users-round", "ai.use"),
        ("Nova campanha", "team:campaign_new", "wand-sparkles", "ai.use"),
        ("Ficha do negócio", "team:brief", "clipboard-list", "ai.use"),
        ("Comercial", "team:comercial", "messages-square", "inbox.reply"),
        ("Cara da TI", "team:ti", "shield-check", "ai.use"),
    ]),
    ("Marketing", [
        ("Criar publicação", "publications:create", "square-plus", "publication.create"),
        ("Publicações", "publications:list", "images", "publication.view"),
        ("Aprovações", "publications:approvals", "badge-check", "publication.approve"),
        ("Calendário editorial", "calendar_editorial:calendar", "calendar-days", "publication.view"),
        ("Campanhas", "campaigns:list", "megaphone", "campaign.view"),
        ("Biblioteca de mídias", "media_library:list", "folder-open", "media.view"),
        ("Editor de artes", "designer:list", "palette", "design.manage"),
        ("Editor de Reels", "growth:reels", "clapperboard", "media.manage"),
        ("Banco de ideias", "campaigns:ideas", "lightbulb", "publication.create"),
        ("Link na bio", "growth:bio", "link-2", "publication.create"),
    ]),
    ("Inteligência artificial", [
        ("Axion AI", "ai:hub", "sparkles", "ai.use"),
        ("Central estratégica", "growth:strategy", "chart-no-axes-combined", "analytics.view"),
        ("Oportunidades", "growth:opportunities", "briefcase-business", "publication.schedule"),
        ("Análise de perfil", "growth:audits", "scan-search", "analytics.view"),
        ("Gerador de legendas", "ai:caption", "pen-line", "ai.use"),
        ("Planejamento mensal", "growth:plan", "calendar-range", "ai.use"),
    ]),
    ("Atendimento", [
        ("Comentários", "inbox:comments", "message-circle", "inbox.view"),
        ("Mensagens", "inbox:messages", "mail", "inbox.view"),
        ("Fila de atendimento", "inbox:board", "columns-3", "inbox.view"),
        ("Menções", "growth:mentions", "at-sign", "inbox.view"),
        ("Repost de clientes", "reposts:list", "repeat-2", "inbox.view"),
        ("Moderação", "inbox:moderation", "shield-check", "inbox.reply"),
        ("Automações", "inbox:automations", "bot", "inbox.reply"),
        ("Respostas rápidas", "inbox:quick_replies", "zap", "inbox.reply"),
    ]),
    ("Tráfego pago", [
        ("Painel de anúncios", "ads:dashboard", "badge-dollar-sign", "ads.view"),
        ("Impulsionar post", "ads:boost_pick", "rocket", "ads.manage"),
        ("Contas de anúncio", "ads:accounts", "wallet", "ads.view"),
    ]),
    ("Relatórios", [
        ("Visão geral", "analytics:report", "chart-no-axes-combined", "analytics.view"),
        ("Crescimento", ("analytics:report_tab", "crescimento"), "trending-up", "analytics.view"),
        ("Engajamento", ("analytics:report_tab", "engajamento"), "heart", "analytics.view"),
        ("Desempenho", ("analytics:report_tab", "desempenho"), "gauge", "analytics.view"),
        ("Reels e ações", ("analytics:report_tab", "reels"), "timer", "analytics.view"),
        ("Público", ("analytics:report_tab", "publico"), "users-round", "analytics.view"),
        ("Relatórios personalizados", ("analytics:report_tab", "personalizado"), "file-chart-column", "analytics.view"),
        ("Melhor horário", "growth:best_time", "clock-3", "analytics.view"),
        ("Concorrentes", "growth:competitors", "swords", "analytics.view"),
        ("Relatório mensal (PDF)", "growth:report", "file-down", "analytics.view"),
    ]),
    ("Configurações", [
        ("Redes sociais", "social_accounts:list", "instagram", None),
        ("Identidade visual", "companies:brand", "swatch-book", "brand.manage"),
        ("Equipe", "companies:team", "users", "team.manage"),
        ("Integrações de IA", "ai:providers", "plug", "ai.configure"),
        ("Integração ApPlanner", "growth:integration", "calendar-sync", "api.manage"),
        ("API", "system_settings:api_keys", "key-round", "api.manage"),
        ("Auditoria", "audit:list", "scroll-text", "audit.view"),
        ("Segurança", "accounts:security", "shield-check", None),
        ("Minhas faturas", "subscriptions:bills", "receipt", "billing.view"),
        ("Meu plano", "subscriptions:mine", "credit-card", None),
        ("Minha conta", "accounts:account", "user-round", None),
    ]),
    ("Administração master", [
        ("Empresas", "companies:master_list", "building", "master"),
        ("Interessados", "core:leads", "contact", "master"),
        ("Usuários", "companies:master_users", "users-round", "master"),
        ("Planos", "subscriptions:plans", "package", "master"),
        ("Link na bio público", "links:master", "link", "master"),
        ("Anúncios do Link na bio", "links:master_ads", "megaphone", "master"),
        ("Assinaturas", "subscriptions:subscriptions", "repeat", "master"),
        ("Financeiro", "subscriptions:finance", "wallet", "master"),
        ("Consumo de IA", "ai:usage", "cpu", "master"),
        ("Monitoramento", "system_settings:monitoring", "activity", "master"),
        ("Logs", "audit:list", "list", "master"),
        ("Backups", "system_settings:backups", "database-backup", "master"),
        ("Configurações globais", "system_settings:legal", "settings", "master"),
    ]),
]


def _url(target):
    try:
        if isinstance(target, tuple):
            return reverse(target[0], args=target[1:])
        return reverse(target)
    except NoReverseMatch:
        return None


def build_menu(request):
    path = request.path
    sections = []
    for title, items in MENU:
        visible = []
        for label, target, icon, cap in items:
            if cap == "master":
                allowed = request.user.is_master
            elif cap is None:
                allowed = True
            else:
                allowed = request.company is not None and user_can(request, cap)
            if not allowed:
                continue
            url = _url(target)
            if url is None:
                continue
            visible.append({"label": label, "url": url, "icon": icon, "active": False})
        if visible:
            sections.append({"title": title, "items": visible})
    # Destaca apenas o item cuja URL é o prefixo mais longo do caminho atual
    best = None
    for sec in sections:
        for item in sec["items"]:
            u = item["url"].split("?")[0]
            if path == u or (u != "/" and path.startswith(u)):
                if best is None or len(u) > len(best["url"].split("?")[0]):
                    best = item
    if best:
        best["active"] = True
    return sections
