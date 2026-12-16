from django.contrib import admin

from .models import Company, Invitation, Membership

admin.site.register(Company)
admin.site.register(Membership)
admin.site.register(Invitation)
