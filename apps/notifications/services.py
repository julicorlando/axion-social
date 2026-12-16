from django.conf import settings
from django.core.mail import send_mail

from apps.companies.models import Membership
from apps.companies.roles import ADMIN, SOCIAL_MEDIA

from .models import Notification


def notify_user(user, title, message="", *, company=None, level="info", link="", email=False):
    n = Notification.objects.create(user=user, company=company, title=title, message=message,
                                    level=level, link=link)
    if email and user.email:
        send_mail(f"[Axion Social] {title}", f"{message}\n\n{settings.SITE_URL}{link}",
                  settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)
    return n


def notify_company(company, title, message="", *, level="info", link="", roles=(ADMIN, SOCIAL_MEDIA),
                   email=False):
    users = {m.user for m in Membership.objects.filter(company=company, is_active=True, role__in=roles)
             .select_related("user") if m.user.is_active}
    if not users:  # empresa sem equipe cadastrada: avisa os usuários MASTER para nada se perder
        from apps.accounts.models import User

        users = set(User.objects.filter(is_master=True, is_active=True))
    for user in users:
        notify_user(user, title, message, company=company, level=level, link=link, email=email)
    return len(users)
