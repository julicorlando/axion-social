from django.contrib import admin

from .models import LoginHistory, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ["email", "full_name", "is_master", "is_active", "totp_enabled", "date_joined"]
    search_fields = ["email", "full_name"]
    exclude = ["password", "totp_secret"]


admin.site.register(LoginHistory)
admin.site.site_header = "Axion Social — Administração técnica"
