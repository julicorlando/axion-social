"""Papéis por empresa e capacidades associadas.

O MASTER é global (User.is_master) e possui todas as capacidades.
As verificações são feitas no backend (mixins, decorators e API),
nunca apenas pela ocultação de botões.
"""

ADMIN = "ADMINISTRADOR"
SOCIAL_MEDIA = "SOCIAL_MEDIA"
DESIGNER = "DESIGNER"
APPROVER = "APROVADOR"
CLIENT = "CLIENTE"

ROLE_CHOICES = [
    (ADMIN, "Administrador"),
    (SOCIAL_MEDIA, "Social media"),
    (DESIGNER, "Designer"),
    (APPROVER, "Aprovador"),
    (CLIENT, "Cliente"),
]

CAPABILITIES = {
    "billing.view": {ADMIN, CLIENT},
    "company.manage": {ADMIN},
    "team.manage": {ADMIN},
    "social.connect": {ADMIN},
    "brand.manage": {ADMIN, DESIGNER},
    "publication.view": {ADMIN, SOCIAL_MEDIA, DESIGNER, APPROVER, CLIENT},
    "publication.create": {ADMIN, SOCIAL_MEDIA, DESIGNER},
    "publication.schedule": {ADMIN, SOCIAL_MEDIA},
    "publication.approve": {ADMIN, APPROVER, CLIENT},
    "campaign.view": {ADMIN, SOCIAL_MEDIA, APPROVER},
    "campaign.manage": {ADMIN, SOCIAL_MEDIA},
    "media.view": {ADMIN, SOCIAL_MEDIA, DESIGNER},
    "media.manage": {ADMIN, SOCIAL_MEDIA, DESIGNER},
    "design.manage": {ADMIN, SOCIAL_MEDIA, DESIGNER},
    "analytics.view": {ADMIN, SOCIAL_MEDIA, CLIENT},
    "ads.view": {ADMIN, SOCIAL_MEDIA, CLIENT},
    "ads.manage": {ADMIN, SOCIAL_MEDIA},
    "inbox.view": {ADMIN, SOCIAL_MEDIA},
    "inbox.reply": {ADMIN, SOCIAL_MEDIA},
    "ai.use": {ADMIN, SOCIAL_MEDIA, DESIGNER},
    "ai.configure": {ADMIN},
    "api.manage": {ADMIN},
    "automation.manage": {ADMIN},
    "audit.view": {ADMIN},
}


def role_has(role: str | None, capability: str) -> bool:
    return bool(role) and role in CAPABILITIES.get(capability, set())


def user_can(request, capability: str) -> bool:
    user = request.user
    if not user.is_authenticated:
        return False
    if user.is_master:
        return True
    membership = getattr(request, "membership", None)
    return membership is not None and role_has(membership.role, capability)
