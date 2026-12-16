# Arquitetura e decisões

## Multiempresa
- `CurrentCompanyMiddleware` resolve `request.company` e `request.membership` a partir da sessão, aceitando apenas empresas vinculadas ao usuário (MASTER vê todas).
- Toda consulta de negócio filtra por `company`. A API e o MCP derivam a empresa **da chave de API**, nunca de parâmetros do cliente.
- Arquivos ficam em `empresas/<uuid-da-empresa>/...` e só são servidos por views que conferem a empresa (ou por URL assinada para a Meta).
- Tarefas Celery recebem apenas IDs e recarregam os objetos do banco, conferindo a empresa da conta social.

## Permissões
`apps/companies/roles.py` define capacidades por papel. Views usam `company_required("capacidade")` / `CompanyRequiredMixin`; a API usa escopos (`read`, `write`, `publish`). O menu apenas reflete as mesmas regras.

## Publicação confiável
- **Fonte de verdade:** PostgreSQL. O Beat roda `dispatch_due_publications` a cada minuto e trava as linhas com `FOR UPDATE SKIP LOCKED`, gravando um `lock_token`. Uma tarefa só age se o token conferir — reentregas do broker não publicam duas vezes.
- **Idempotência:** IDs de container são persistidos a cada passo; `publish_requested_at` é gravado **antes** do `media_publish`.
- **Timeout = desconhecido:** vai para `AGUARDANDO_RECONCILIACAO`; `reconcile` consulta o container (`PUBLISHED`/`FINISHED`/`EXPIRED`) e a lista de mídias antes de decidir.
- **Recuperação:** `recover_stuck_publications` devolve publicações presas em `PROCESSANDO` (worker reiniciado).
- **Erros:** transitórios → backoff exponencial até `PUBLISH_MAX_ATTEMPTS`; token inválido → conta marcada como expirada e equipe notificada; erros definitivos → `FALHOU` com a mensagem da Meta.
- **Datas:** gravadas em UTC; exibidas e editadas no fuso da empresa (padrão America/Recife).

## Métricas
Somente valores retornados pela API. Métricas não suportadas ficam `NULL` e aparecem como “Indisponível” — nunca como zero.

## Criptografia
Tokens e chaves de IA usam `EncryptedTextField` (Fernet/MultiFernet). `FIELD_ENCRYPTION_KEYS` aceita várias chaves para rotação.
