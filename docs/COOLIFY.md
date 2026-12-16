# Implantação no Coolify

Painel: `https://coolify.axionwebdigital.com.br` · Domínio: `https://social.applanner.com.br`

> O Axion Social é um recurso **separado** do ApPlanner. Não reutilize o banco, os volumes nem as variáveis do ApPlanner.

## 1. DNS
Crie um registro `A` (ou `CNAME`) para `social.applanner.com.br` apontando para o servidor do Coolify.

## 2. Repositório
1. Publique este projeto em `github.com/julicorlando/axion-social`.
2. No Coolify: **Projects › + New › Resource › Private Repository (GitHub App)** e selecione o repositório, branch `main`.
3. **Build Pack:** `Docker Compose` · arquivo: `docker-compose.yml`.

## 3. Domínio
Na aba do serviço **web**, informe `https://social.applanner.com.br` (porta interna `8000`). O Coolify emite o certificado HTTPS.
Os serviços `worker`, `beat`, `db` e `redis` não precisam de domínio.

## 4. Variáveis de ambiente
O Coolify lista automaticamente as variáveis usadas no `docker-compose.yml`. Preencha no mínimo:

| Variável | Como gerar / valor |
|---|---|
| `SERVICE_BASE64_64_DJANGOSECRET` | **gerada automaticamente** pelo Coolify (SECRET_KEY) |
| `SERVICE_BASE64_64_FIELDENCRYPTION` | **gerada automaticamente** (chave de criptografia dos tokens) — **copie e guarde uma cópia segura** |
| `SERVICE_PASSWORD_POSTGRES` | **gerada automaticamente** (senha do PostgreSQL) |
| `SITE_URL` | `https://social.applanner.com.br` |
| `ALLOWED_HOSTS` | `social.applanner.com.br` |
| `CSRF_TRUSTED_ORIGINS` | `https://social.applanner.com.br` |
| `INSTAGRAM_APP_ID` / `INSTAGRAM_APP_SECRET` | painel da Meta (veja `docs/META.md`) |
| `META_WEBHOOK_VERIFY_TOKEN` | texto aleatório que você também informa na Meta |
| `EMAIL_*` | SMTP para recuperação de senha e convites |

Marque `INSTAGRAM_APP_SECRET` e `EMAIL_HOST_PASSWORD` como **secretas**.

## 5. Deploy
Clique em **Deploy**. O container `web` executa automaticamente `migrate` e `bootstrap_axion` (idempotente) antes de subir o Gunicorn. O healthcheck usa `/health/`.

## 6. Primeiro acesso (MASTER)
No Coolify, abra o **Terminal** do container `web` e execute:
```bash
python manage.py create_master --email seu@email.com --name "Seu Nome"
```
A senha é pedida de forma interativa (não fica no histórico). Depois, entre em `https://social.applanner.com.br/login/`, ative o 2FA em **Segurança** e vincule-se à empresa **ApPlanner** em **Administração master › Empresas › Convidar**.

## 7. Backups
- **Banco:** no recurso, aba **Backups**, agende diário com retenção e destino S3. Alternativa manual: `./scripts/backup.sh` no container.
- **Mídias:** volume `axion_media` (inclua no backup do servidor) ou use S3/MinIO com `USE_S3=1`.

## 8. Atualizações
Cada push na `main` roda o CI (GitHub Actions). Ative **Auto Deploy** no Coolify para implantar após o merge.

## 9. IA local (Ollama)
O serviço `ollama` sobe junto com o stack (volume `axion_ollama`, limite de memória `OLLAMA_MEMORY_LIMIT`, padrão 6 GB).
Na primeira subida o worker baixa o modelo `OLLAMA_MODEL` (padrão `qwen2.5:3b`, ≈2 GB) e cria o provedor global de IA.
- Trocar de modelo: altere `OLLAMA_MODEL` e faça Redeploy (o download acontece sozinho).
- Desativar: `OLLAMA_BASE_URL=off`.
- Em CPU, respostas levam de 30 s a 2 min. Provedores pagos (Claude/OpenAI/Gemini) cadastrados na empresa têm prioridade; se falharem, o Ollama assume.

## 10. Webhooks da Meta
O token de verificação é gerado pelo Coolify em `SERVICE_PASSWORD_METAWEBHOOK`. Copie o valor e cole no painel da Meta
(Webhooks › Instagram), com a URL `https://social.applanner.com.br/webhooks/meta/`, e assine o campo `comments`.
