# Roadmap — Axion Social

## ✅ Fase 1 — Base de produção (entregue)
Autenticação completa com 2FA e sessões · multiempresa com papéis · Instagram via API oficial (OAuth, tokens criptografados, renovação, webhooks, exclusão de dados) · central de publicações · agendamento confiável com reconciliação · calendário editorial · biblioteca de mídias · editor de artes com templates · campanhas e banco de ideias · dashboard e relatórios com métricas reais · comentários · IA opcional (legendas e planejamento) · API REST · servidor MCP · administração master · Docker/Coolify · CI.

## 🔜 Fase 2 — Aguardando a especificação completa
A especificação recebida foi interrompida na seção **18. Central de Inteligência Artificial**. Os itens abaixo dependem do restante do documento:
- Central de IA completa: Agente de marketing, Piloto automático, Análise inteligente.
- Geração de imagens por IA (provedores compatíveis) integrada ao editor.
- Automações (regras e gatilhos).
- Cobrança automática (gateway de pagamento em BRL: Pix/boleto/cartão) e emissão de faturas.
- Relatórios em PDF com a marca da empresa.

## 🔒 Dependem de aprovação da Meta
- Mensagens diretas (`instagram_business_manage_messages`) — tela já preparada.
- Acesso avançado para atender empresas fora do modo de desenvolvimento (Revisão do app + Verificação da empresa).

## 💡 Ideias
- Upload retomável de vídeos grandes (`rupload.facebook.com`).
- Outras redes (Facebook Páginas, TikTok, LinkedIn) reutilizando `social_accounts`.
- Django Channels para atualizar status em tempo real (hoje: notificações + recarregar).
