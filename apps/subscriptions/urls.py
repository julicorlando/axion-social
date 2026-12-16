from django.urls import path

from . import views

app_name = "subscriptions"

urlpatterns = [
    path("meu-plano/", views.my_plan, name="mine"),
    path("master/planos/", views.plans, name="plans"),
    path("master/planos/<int:pk>/", views.plans, name="plan_edit"),
    path("master/assinaturas/", views.subscriptions, name="subscriptions"),
    path("master/financeiro/", views.finance, name="finance"),
    path("master/financeiro/<int:pk>/pago/", views.invoice_paid, name="invoice_paid"),
]
