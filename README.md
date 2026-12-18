# AXION SOCIAL

**Sua marca. Seu conteúdo. No momento certo.**

Plataforma de gerenciamento de redes sociais e automação de marketing digital da **Axion Web Digital**.
Primeira empresa: **ApPlanner** (Instagram [@applannerbr](https://instagram.com/applannerbr)).
Domínio: `https://social.applanner.com.br` — sistema **independente** do ApPlanner principal (banco, containers, volumes e credenciais próprios).

---

## Funcionalidades

| Área | O que já funciona |
|---|---|
| **Contas e segurança** | Usuário customizado por e-mail, login com bloqueio temporário, 2FA (TOTP), recuperação/alteração de senha, confirmação de e-mail, convites, histórico de login, sessões ativas com encerramento remoto, registro de IP configurável (LGPD), comando seguro `create_master` |
| **Multiempresa (SaaS)** | Empresas com dados cadastrais, identidade visual, plano e limites; usuário em várias empresas com papéis diferentes; seletor no cabeçalho; isolamento em consultas, arquivos, API, MCP, webhooks e tarefas |
| **Perfis** | MASTER, Administrador, Social media, Designer, Aprovador e Cliente — validados **no backend** |
| **Instagram (API oficial)** | OAuth com Instagram Login (preferencial) e Facebook Login (opcional), `state` de uso único, bloqueio de reutilização de código, tokens criptografados (Fernet), renovação automática, monitoramento de expiração, validação de permissões, webhooks com verificação de assinatura e deduplicação, callbacks de exclusão de dados e desautorização |
| **Publicações** | Imagem, carrossel (2–10), Reels e Stories; legenda, hashtags, primeiro comentário, texto alternativo, sinalização de conteúdo gerado por IA; upload múltiplo com arrastar e soltar, ordenação, pré-visualização estilo Instagram, validação de formato/proporção/duração, rascunho, aprovação, agendamento, publicação imediata, reagendamento, cancelamento, duplicação e histórico |
| **Agendamento** | Celery + Beat com PostgreSQL como fonte de verdade (`SELECT … FOR UPDATE SKIP LOCKED`), backoff exponencial, limite de tentativas, recuperação após reinício, controle de containers da Meta (status/expiração), cota de 24h, reconciliação após timeout (nunca publica em duplicidade), notificações |
| **Calendário editorial** | FullCalendar (mês/semana/dia/lista), arrastar para reagendar, miniaturas, cores por status, filtros, feriados e datas comemorativas brasileiras, destaque de dias sem publicação, clique na data para criar |
| **Biblioteca de mídias** | Por empresa, pastas, tags, busca, favoritos, miniaturas, metadados (dimensões, duração, codec), controle de armazenamento, lixeira e restauração, histórico de uso. Arquivos **nunca** ficam públicos: a Meta recebe URLs HTTPS assinadas e temporárias |
| **Editor de artes (estilo Canva)** | Fabric.js com várias páginas (carrossel), 12 modelos com prévia, 22 fontes locais e combinações prontas, formas, molduras de foto (arrastar e encaixar), adesivos, ~1.900 ícones, efeitos de texto (sombra, contorno, destaque, espaçamento), filtros de foto (brilho, contraste, saturação, desfoque, P&B, sépia), recorte em círculo/arredondado, guias inteligentes com encaixe, grade e áreas seguras do story, painel de camadas, redimensionar arte, zoom, atalhos (Ctrl+C/V/D/G/Z/Y/S), envio de imagens, exportação PNG/JPEG de todas as páginas e envio direto como carrossel/story/imagem |
| **Artes automáticas** | `aplicar_pacote_conteudo`: aplica um pacote JSON de legendas e gera artes profissionais (story e feed) por segmento, reaproveitando as fotos das artes existentes |
| **Campanhas** | Campanhas com objetivo, público, período, cor e hashtags; banco de ideias |
| **Relatórios** | Dashboard e relatórios com **somente métricas reais** da API (métrica ausente = “Indisponível”), crescimento, engajamento, melhores dias/horários, desempenho por formato, comparativo mensal, exportação CSV |
| **Atendimento** | Comentários (webhook + sincronização), resposta, ocultar, respostas rápidas |
| **Sincronização em tempo real** | Webhooks da Meta (instantâneo) + sincronização rápida a cada 3 min (perfil, mídias novas, curtidas/comentários e comentários novos, inclusive de posts feitos direto no app) + métricas das mídias recentes a cada 30 min + insights da conta de hora em hora. Painel e caixa de comentários atualizam sozinhos (“Ao vivo”) |
| **IA** | **Ollama local já incluído no stack** (modelo `qwen2.5:3b`, sem custo por uso) como provedor global; OpenAI, Anthropic Claude e Google Gemini opcionais por empresa, com **fallback automático** entre provedores; gerador de legendas, planejamento mensal, tom de voz da marca, créditos por plano e consumo |
| **Repost de clientes** | Marcações em stories (webhook de mensagens) viram mídia na biblioteca na hora, pedido de autorização no direct, e com o SIM o Axion monta o story de repost com moldura e créditos e envia para aprovação |
| **API e agentes** | API REST `/api/v1/` com chaves por empresa e escopos, documentação em `/api/docs/`, servidor **MCP** em `/mcp/` para agentes externos de IA |
| **Administração master** | Empresas (suspender/reativar), usuários, planos, assinaturas, financeiro (BRL), consumo de IA, monitoramento, auditoria, backups, textos jurídicos editáveis |

## Stack

Python 3.12 · Django 5.2 LTS · Django REST Framework · PostgreSQL 16 · Redis 7 · Celery 5 + django-celery-beat · Gunicorn · WhiteNoise · Pillow · FFmpeg · cryptography · HTTPX
Frontend: Django Templates · Tailwind CSS 4 (compilado localmente) · HTMX · Alpine.js · Chart.js · FullCalendar · Lucide · Fabric.js — **sem CDN em produção**.

## Estrutura

```
config/            settings, urls, celery, wsgi/asgi
apps/
  accounts/        usuário, login, 2FA, sessões, convites
  companies/       empresas, vínculos, papéis, middleware multiempresa
  social_accounts/ contas sociais conectadas
  instagram/       cliente da Graph API, OAuth, publicação, webhooks, exclusão de dados
  publications/    modelos, regras, validação e telas de publicações
  scheduler/       tarefas Celery de despacho, publicação e reconciliação
  calendar_editorial/ media_library/ designer/ campaigns/
  analytics/ inbox/ artificial_intelligence/ notifications/
  subscriptions/ system_settings/ audit/ api/ mcp_server/ dashboard/ core/
templates/  static/  assets/  docker/  scripts/  tests/  docs/
```

## Rodando localmente

Pré-requisitos: Python 3.12, Node 22, PostgreSQL, Redis e FFmpeg.

```bash
cp .env.example .env          # ajuste DEBUG=1, SECRET_KEY, DATABASE_URL, REDIS_URL, SITE_URL=http://localhost:8000
pip install -r requirements/dev.txt
npm ci && npm run build       # Tailwind + bibliotecas JS em static/
python manage.py migrate
python manage.py bootstrap_axion                 # planos, páginas jurídicas (rascunho) e empresa ApPlanner
python manage.py create_master --email voce@exemplo.com --name "Seu Nome"
python manage.py runserver
celery -A config worker -l info                  # em outro terminal
celery -A config beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
```

Ou com Docker:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
docker compose exec web python manage.py create_master --email voce@exemplo.com --name "Seu Nome"
```

## Testes

```bash
TESTING=1 python manage.py test tests
ruff check apps config tests
```

A suíte cobre: autenticação, bloqueio, 2FA, sessões remotas, criptografia de tokens, isolamento entre empresas, permissões por papel, OAuth (state, reutilização de código, callback), webhooks (assinatura e deduplicação), exclusão de dados e desautorização, URLs assinadas, fluxo completo de publicação (sucesso, timeout + reconciliação, erro transitório, token inválido, container em processamento, recuperação de travadas, proteção contra duplicidade), regras de validação, aprovação, API REST, MCP e healthcheck.

## Implantação

- **Coolify:** veja [`docs/COOLIFY.md`](docs/COOLIFY.md)
- **Aplicativo da Meta:** veja [`docs/META.md`](docs/META.md)
- **Arquitetura e decisões:** veja [`docs/ARQUITETURA.md`](docs/ARQUITETURA.md)
- **Próximos passos:** veja [`ROADMAP.md`](ROADMAP.md)

## URLs públicas

| Uso | Caminho |
|---|---|
| Página inicial / Login / Dashboard | `/` · `/login/` · `/dashboard/` |
| Conectar Instagram / Callback | `/integracoes/instagram/conectar/` · `/integracoes/instagram/callback/` |
| Callback Facebook | `/integracoes/facebook/callback/` |
| Webhooks Meta | `/webhooks/meta/` |
| Privacidade / Termos / Exclusão de dados | `/privacidade/` · `/termos/` · `/exclusao-de-dados/` |
| Callback de exclusão / Desautorização | `/meta/data-deletion/` · `/meta/deauthorize/` |
| API / Documentação / MCP / Healthcheck | `/api/v1/` · `/api/docs/` · `/mcp/` · `/health/` |

Todas são montadas a partir de `SITE_URL`, configurável por variável de ambiente.

## Segurança — pontos importantes

- Nenhuma senha padrão é criada. O primeiro MASTER é criado pelo comando `create_master`.
- Senhas do Instagram/Facebook nunca são solicitadas. Sem scraping, Selenium ou APIs privadas.
- Guarde `FIELD_ENCRYPTION_KEYS` fora do servidor: sem ela, os tokens salvos não podem ser lidos após uma restauração.
- Os textos jurídicos são **rascunhos** e precisam de revisão por um advogado antes de enviar o app para revisão da Meta.

© Axion Web Digital
