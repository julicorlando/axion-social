"""Servidor MCP (Model Context Protocol) via HTTP para agentes externos de IA.

Transporte: Streamable HTTP (POST JSON-RPC 2.0, respostas em JSON).
Autenticação: Authorization: Bearer <chave de API da empresa>.
Todas as ferramentas operam apenas sobre a empresa dona da chave.
"""

import json
from datetime import timedelta

from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

from apps.analytics import selectors
from apps.api.authentication import resolve_api_key
from apps.media_library.models import MediaAsset
from apps.publications import services
from apps.publications.models import PostType, Publication
from apps.social_accounts.models import SocialAccount

PROTOCOL_VERSION = "2025-06-18"

TOOLS = [
    {"name": "listar_contas", "description": "Lista as contas sociais conectadas da empresa.",
     "inputSchema": {"type": "object", "properties": {}}, "scope": "read"},
    {"name": "listar_publicacoes", "description": "Lista publicações, opcionalmente filtradas por status.",
     "inputSchema": {"type": "object", "properties": {
         "status": {"type": "string", "description": "RASCUNHO, AGENDADO, PUBLICADO, FALHOU..."},
         "limite": {"type": "integer", "minimum": 1, "maximum": 50}}}, "scope": "read"},
    {"name": "listar_midias", "description": "Lista mídias da biblioteca (imagens e vídeos).",
     "inputSchema": {"type": "object", "properties": {"busca": {"type": "string"}}}, "scope": "read"},
    {"name": "criar_rascunho", "description": "Cria uma publicação em rascunho para revisão humana.",
     "inputSchema": {"type": "object", "required": ["titulo", "legenda"], "properties": {
         "titulo": {"type": "string"}, "legenda": {"type": "string"}, "hashtags": {"type": "string"},
         "sinalizar_ia": {"type": "boolean", "description": "Exibir o selo de conteúdo gerado por IA no Instagram"},
         "tipo": {"type": "string", "enum": [c[0] for c in PostType.choices]},
         "conta_id": {"type": "integer"}, "midia_ids": {"type": "array", "items": {"type": "integer"}},
         "data_sugerida": {"type": "string", "description": "ISO 8601"}}}, "scope": "write"},
    {"name": "agendar_publicacao", "description": "Agenda uma publicação existente (exige escopo publish).",
     "inputSchema": {"type": "object", "required": ["uuid", "data_hora"], "properties": {
         "uuid": {"type": "string"}, "data_hora": {"type": "string", "description": "ISO 8601 com fuso"}}},
     "scope": "publish"},
    {"name": "resumo_metricas", "description": "Resumo de métricas reais dos últimos N dias (nulos = indisponível).",
     "inputSchema": {"type": "object", "properties": {"dias": {"type": "integer", "minimum": 1, "maximum": 90}}},
     "scope": "read"},
    {"name": "resumo_trafego", "description": "Tráfego pago (Meta Ads): investimento, resultados e campanhas dos "
     "últimos N dias. Somente leitura.",
     "inputSchema": {"type": "object", "properties": {"dias": {"type": "integer", "minimum": 1, "maximum": 90}}},
     "scope": "read"},
]


def _rpc_error(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _text(data, is_error=False):
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, default=str, indent=2)}],
            "isError": is_error}


def call_tool(key, name, args):
    company = key.company
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if tool is None:
        return _text({"erro": f"Ferramenta desconhecida: {name}"}, True)
    if tool["scope"] not in key.scopes:
        return _text({"erro": f"A chave não possui o escopo '{tool['scope']}'."}, True)
    if name == "listar_contas":
        return _text([{"id": a.pk, "usuario": a.username, "status": a.status, "seguidores": a.followers_count}
                      for a in SocialAccount.objects.filter(company=company)])
    if name == "listar_publicacoes":
        qs = Publication.objects.filter(company=company)
        if args.get("status"):
            qs = qs.filter(status=args["status"])
        limit = min(int(args.get("limite") or 20), 50)
        return _text([{"uuid": str(p.uuid), "titulo": p.title, "status": p.status, "tipo": p.post_type,
                       "agendada_para": p.scheduled_at, "link": p.permalink} for p in qs[:limit]])
    if name == "listar_midias":
        qs = MediaAsset.objects.filter(company=company, deleted_at__isnull=True, kind__in=["IMAGEM", "VIDEO"])
        if args.get("busca"):
            qs = qs.filter(original_name__icontains=args["busca"])
        return _text([{"id": m.pk, "nome": str(m), "tipo": m.kind, "largura": m.width, "altura": m.height}
                      for m in qs[:50]])
    if name == "criar_rascunho":
        acc = None
        if args.get("conta_id"):
            acc = SocialAccount.objects.filter(company=company, pk=args["conta_id"]).first()
        when = parse_datetime(args.get("data_sugerida") or "") if args.get("data_sugerida") else None
        tipo = args.get("tipo") if args.get("tipo") in dict(PostType.choices) else PostType.IMAGE
        pub = Publication.objects.create(company=company, social_account=acc, title=str(args["titulo"])[:150],
                                         caption=str(args["legenda"])[:2200], hashtags=str(args.get("hashtags", "")),
                                         post_type=tipo, scheduled_at=when, timezone=company.timezone,
                                         created_by=key.created_by,
                                         is_ai_generated=bool(args.get("sinalizar_ia", False)))
        services.set_media(pub, [int(i) for i in args.get("midia_ids", [])][:10])
        services.record(pub, "criada_mcp", key.created_by, message=f"Chave {key.name}")
        return _text({"uuid": str(pub.uuid), "status": pub.status, "mensagem": "Rascunho criado para revisão."})
    if name == "agendar_publicacao":
        pub = Publication.objects.filter(company=company, uuid=args.get("uuid")).first()
        when = parse_datetime(args.get("data_hora", ""))
        if pub is None or when is None:
            return _text({"erro": "Publicação ou data inválida."}, True)
        try:
            services.schedule(pub, key.created_by, when)
        except services.PublicationError as exc:
            return _text({"erro": str(exc)}, True)
        return _text({"uuid": str(pub.uuid), "status": pub.status})
    if name == "resumo_metricas":
        days = min(max(int(args.get("dias") or 30), 1), 90)
        end = timezone.now().date()
        summary = selectors.account_summary(company, end - timedelta(days=days - 1), end)
        return _text(summary)
    if name == "resumo_trafego":
        from apps.ads import services as ads

        days = min(max(int(args.get("dias") or 30), 1), 90)
        end = timezone.now().date()
        start = end - timedelta(days=days - 1)
        summ = ads.summary(company, start, end)
        summ.pop("series", None)
        camps = [{"nome": c.name, "status": c.status, "objetivo": c.objective_label, "orcamento_diario": c.daily_budget,
                  "investido": c.p_spend, "resultados": c.p_results, "custo_por_resultado": c.p_cpr}
                 for c in ads.campaigns_with_metrics(company, start, end)[:30]]
        return _text({"resumo": summ, "campanhas": camps})
    return _text({"erro": "Não implementado."}, True)


def handle(key, msg):
    method, id_ = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": id_, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "axion-social", "version": "1.0.0"},
            "instructions": f"Ferramentas de marketing da empresa {key.company}. Publicações criadas ficam em rascunho.",
        }}
    if method and method.startswith("notifications/"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": [
            {k: v for k, v in t.items() if k != "scope"} for t in TOOLS]}}
    if method == "tools/call":
        params = msg.get("params") or {}
        return {"jsonrpc": "2.0", "id": id_, "result": call_tool(key, params.get("name"), params.get("arguments") or {})}
    return _rpc_error(id_, -32601, "Método não encontrado")


@csrf_exempt
def mcp_endpoint(request):
    if request.method == "GET":
        return HttpResponse(status=405)
    if request.method != "POST":
        return HttpResponse(status=405)
    header = request.headers.get("Authorization", "")
    key = resolve_api_key(header[7:].strip()) if header.startswith("Bearer ") else None
    if key is None:
        resp = JsonResponse(_rpc_error(None, -32001, "Não autorizado"), status=401)
        resp["WWW-Authenticate"] = "Bearer"
        return resp
    try:
        body = json.loads(request.body)
    except ValueError:
        return JsonResponse(_rpc_error(None, -32700, "JSON inválido"), status=400)
    if isinstance(body, list):
        out = [r for r in (handle(key, m) for m in body) if r is not None]
        return JsonResponse(out, safe=False) if out else HttpResponse(status=202)
    result = handle(key, body)
    if result is None:
        return HttpResponse(status=202)
    return JsonResponse(result)
