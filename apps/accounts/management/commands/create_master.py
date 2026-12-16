"""Cria o primeiro usuário MASTER de forma segura.

Uso:
    python manage.py create_master --email voce@dominio.com --name "Seu Nome"
A senha é solicitada de forma interativa (não aparece no histórico do shell)
ou lida da variável MASTER_PASSWORD em execuções não interativas.
"""

import getpass
import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User


class Command(BaseCommand):
    help = "Cria o primeiro usuário MASTER da plataforma."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", required=True)
        parser.add_argument("--no-input", action="store_true", help="Lê a senha de MASTER_PASSWORD.")

    def handle(self, *args, **opts):
        email = opts["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise CommandError("Já existe um usuário com este e-mail.")
        if opts["no_input"]:
            password = os.environ.get("MASTER_PASSWORD", "")
            if not password:
                raise CommandError("Defina MASTER_PASSWORD para o modo não interativo.")
        else:
            password = getpass.getpass("Senha: ")
            if password != getpass.getpass("Confirme a senha: "):
                raise CommandError("As senhas não conferem.")
        try:
            validate_password(password, User(email=email, full_name=opts["name"]))
        except ValidationError as exc:
            raise CommandError("Senha fraca: " + " ".join(exc.messages)) from exc
        User.objects.create_superuser(email=email, password=password, full_name=opts["name"])
        self.stdout.write(self.style.SUCCESS(f"Usuário MASTER {email} criado."))
