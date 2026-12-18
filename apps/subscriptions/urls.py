from django.urls import path

from . import billing, pix, views

app_name = "subscriptions"

urlpatterns = [
    path("pix/links/", pix.start, name="links_pix"),
    path("pix/fatura/<int:pk>/", pix.start, name="invoice_pix"),
    path("pix/<uuid:key>/", pix.detail, name="pix"),
    path("pix/<uuid:key>/qr/", pix.qr, name="pix_qr"),
    path("faturas/", billing.bills, name="bills"),
    path("faturas/<int:pk>/boleto/", billing.download, name="download"),
    path("faturas/<int:pk>/pagar/", billing.checkout, name="checkout"),
    path("faturas/<int:pk>/consultar/", billing.refresh, name="refresh"),
    path("mercadopago/webhook/", billing.hook, name="mp_hook"),
    path("master/financeiro/<int:pk>/boleto/", billing.upload, name="upload"),
    path("meu-plano/", views.my_plan, name="mine"),
    path("master/planos/", views.plans, name="plans"),
    path("master/planos/<int:pk>/", views.plans, name="plan_edit"),
    path("master/assinaturas/", views.subscriptions, name="subscriptions"),
    path("master/financeiro/", views.finance, name="finance"),
    path("master/financeiro/<int:pk>/pago/", views.invoice_paid, name="invoice_paid"),
]
