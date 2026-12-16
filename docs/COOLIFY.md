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
| `SECRET_KEY` | `python -c "import secrets; print(secrets.token_urlsafe(60))"` |
| `FIELD_ENCRYPTION_KEYS` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` — **guarde uma cópia segura** |
| `POSTGRES_PASSWORD` | senha forte exclusiva |
| `SITE_URL` | `https://social.applanner.com.br` |
| `ALLOWED_HOSTS` | `social.applanner.com.br` |
| `CSRF_TRUSTED_ORIGINS` | `https://social.applanner.com.br` |
| `INSTAGRAM_APP_ID` / `INSTAGRAM_APP_SECRET` | painel da Meta (veja `docs/META.md`) |
| `META_WEBHOOK_VERIFY_TOKEN` | texto aleatório que você também informa na Meta |
| `EMAIL_*` | SMTP para recuperação de senha e convites |

Marque `SECRET_KEY`, `FIELD_ENCRYPTION_KEYS`, `POSTGRES_PASSWORD`, `INSTAGRAM_APP_SECRET` e `EMAIL_HOST_PASSWORD` como **secretas**.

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
