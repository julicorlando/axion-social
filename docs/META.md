# Configuração do aplicativo da Meta (Instagram)

Referência oficial: Instagram Platform — Instagram API com Instagram Login (developers.facebook.com/docs/instagram-platform).
A versão da Graph API é configurável em `META_GRAPH_API_VERSION` (padrão `v26.0`). Confira a versão vigente antes de publicar.

## Pré-requisitos
- Conta **profissional** do Instagram (@applannerbr) — Empresa ou Criador de conteúdo.
- Conta de desenvolvedor Meta e um **Portfólio Empresarial** (Business Manager) da Axion Web Digital.

## Atenção: apps novos usam o login unificado
Desde 2026 a Meta não oferece mais a “Configuração da API com login do Instagram” para apps novos. O Axion Social usa então a **API do Instagram com login unificado** (Login do Facebook para Empresas):
- `FACEBOOK_APP_ID` = ID do app · `FACEBOOK_APP_SECRET` = chave secreta (Configurações do app › Básico)
- `FACEBOOK_LOGIN_CONFIG_ID` = Identificação da configuração criada em Casos de uso › API do Instagram › Configuração da API com login unificado
- `FACEBOOK_LOGIN_PAGE_CONFIG_ID` = Identificação da configuração "Instagram via Pagina" (token de acesso do usuário). Habilita o botão **Conectar via Página**, usado para contas que a própria empresa administra: mensagens do Direct funcionam com acesso padrão pela Página vinculada.
- URL de redirecionamento: `https://social.applanner.com.br/integracoes/facebook/callback/`
- O token gerado é de usuário do sistema e não expira.

As seções abaixo descrevem o fluxo antigo (Instagram Login), mantido para apps que ainda o possuem.

## 1. Criar o app
1. developers.facebook.com › **Meus apps › Criar app** › caso de uso **“Gerenciar mensagens e conteúdo no Instagram”** (tipo Empresa).
2. Em **Instagram › Configuração da API com login do Instagram**, copie o **ID do app do Instagram** e a **Chave secreta** → `INSTAGRAM_APP_ID` e `INSTAGRAM_APP_SECRET`.

## 2. Login do Instagram (OAuth)
Em **Configurar login empresarial do Instagram**, cadastre:
- **URI de redirecionamento OAuth:** `https://social.applanner.com.br/integracoes/instagram/callback/`
- **URL de cancelamento de autorização:** `https://social.applanner.com.br/meta/deauthorize/`
- **URL de solicitação de exclusão de dados:** `https://social.applanner.com.br/meta/data-deletion/`

Permissões solicitadas (variável `INSTAGRAM_SCOPES`):
`instagram_business_basic`, `instagram_business_content_publish`, `instagram_business_manage_comments`, `instagram_business_manage_insights`.
Mensagens diretas exigem também `instagram_business_manage_messages` (adicione quando for usar e passar na revisão).

## 3. Webhooks
Em **Webhooks** (produto Instagram):
- **URL de callback:** `https://social.applanner.com.br/webhooks/meta/`
- **Token de verificação:** o mesmo valor de `META_WEBHOOK_VERIFY_TOKEN`
- Assine o campo `comments` (e `mentions`, se desejar).
A plataforma valida o cabeçalho `X-Hub-Signature-256` com a chave secreta do app e descarta eventos duplicados.

## 4. Configurações básicas do app
- **URL da Política de Privacidade:** `https://social.applanner.com.br/privacidade/`
- **URL dos Termos de Serviço:** `https://social.applanner.com.br/termos/`
- **Instruções de exclusão de dados:** `https://social.applanner.com.br/exclusao-de-dados/`
- **Domínios do app:** `social.applanner.com.br`
- Ícone: use `static/img/icon-512.png`.

> Os textos jurídicos são rascunhos editáveis em **Administração master › Configurações globais**. Revise com um advogado e desmarque “rascunho” antes de solicitar a revisão.

## 5. Modo de desenvolvimento x produção
- Em desenvolvimento, adicione @applannerbr como **testador do Instagram** (Funções do app) e aceite o convite no Instagram (Configurações › Apps e sites › Convites de testador).
- Para outras empresas usarem a plataforma, envie o app para **Revisão do app** solicitando acesso avançado às permissões acima, com vídeo demonstrando cada uso, e conclua a **Verificação da empresa**.

## 6. Facebook Login (opcional)
Use apenas se algum recurso exigir esse fluxo (ex.: contas vinculadas a Páginas). Crie o produto **Facebook Login for Business**, cadastre o redirecionamento `https://social.applanner.com.br/integracoes/facebook/callback/` e preencha `FACEBOOK_APP_ID` e `FACEBOOK_APP_SECRET`.

## 7. Como a publicação funciona
1. A mídia é convertida para JPEG (imagens) e servida por uma **URL HTTPS assinada e temporária** — a biblioteca nunca fica pública.
2. O sistema cria o container (`POST /{ig-id}/media`), acompanha o `status_code` e, quando `FINISHED`, chama `POST /{ig-id}/media_publish`.
3. Antes de publicar, consulta `content_publishing_limit` (50 publicações por 24h).
4. Se a resposta da Meta se perder (timeout), a publicação vai para **AGUARDANDO_RECONCILIACAO**: o sistema verifica o container e a lista de mídias antes de qualquer nova tentativa.
