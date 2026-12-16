from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.core.crypto import EncryptedTextField


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("O e-mail é obrigatório.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.update(is_staff=True, is_superuser=True, is_master=True, email_verified=True)
        return self._create_user(email, password, **extra)

    def get_by_natural_key(self, username):
        return self.get(email__iexact=username)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField("e-mail", unique=True)
    full_name = models.CharField("nome completo", max_length=150)
    phone = models.CharField("telefone", max_length=30, blank=True)
    avatar = models.ImageField("foto", upload_to="avatars/", blank=True)
    is_active = models.BooleanField("ativo", default=True)
    is_staff = models.BooleanField("acesso ao admin Django", default=False)
    is_master = models.BooleanField("usuário MASTER", default=False)
    email_verified = models.BooleanField("e-mail confirmado", default=False)
    totp_secret = EncryptedTextField("segredo 2FA", blank=True, default="")
    totp_enabled = models.BooleanField("2FA ativo", default=False)
    theme = models.CharField("tema", max_length=10, default="system",
                             choices=[("system", "Sistema"), ("light", "Claro"), ("dark", "Escuro")])
    date_joined = models.DateTimeField("cadastrado em", default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name or self.email

    def save(self, *args, **kwargs):
        self.email = (self.email or "").lower().strip()
        super().save(*args, **kwargs)

    @property
    def first_name(self):
        return (self.full_name or self.email).split(" ")[0]

    @property
    def initials(self):
        parts = (self.full_name or self.email).split()
        return "".join(p[0] for p in parts[:2]).upper()


class LoginAttempt(models.Model):
    """Tentativas de login (para bloqueio temporário)."""

    email = models.EmailField(db_index=True)
    ip_hash = models.CharField(max_length=64, db_index=True)
    success = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "tentativa de login"


class LoginHistory(models.Model):
    EVENTS = [
        ("login", "Login"),
        ("logout", "Logout"),
        ("failed", "Falha"),
        ("locked", "Bloqueado"),
        ("2fa_failed", "2FA inválido"),
    ]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="login_history")
    event = models.CharField(max_length=20, choices=EVENTS)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "histórico de login"


class UserSession(models.Model):
    """Vincula sessões Django ao usuário, permitindo encerramento remoto."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sessions")
    session_key = models.CharField(max_length=40, unique=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-last_seen"]

    @property
    def device(self):
        ua = self.user_agent.lower()
        if "iphone" in ua or "ipad" in ua:
            return "iOS"
        if "android" in ua:
            return "Android"
        if "windows" in ua:
            return "Windows"
        if "mac os" in ua:
            return "macOS"
        if "linux" in ua:
            return "Linux"
        return "Dispositivo desconhecido"
