from django.urls import path

from . import views

app_name = "inbox"

urlpatterns = [
    path("comentarios/", views.comments, name="comments"),
    path("comentarios/sincronizar/", views.sync_comments, name="sync"),
    path("comentarios/<int:pk>/responder/", views.reply, name="reply"),
    path("comentarios/<int:pk>/ocultar/", views.hide, name="hide"),
    path("mensagens/", views.direct_messages, name="messages"),
    path("mensagens/sincronizar/", views.messages_sync, name="messages_sync"),
    path("mensagens/<int:pk>/", views.direct_messages, name="conversation"),
    path("mensagens/<int:pk>/responder/", views.message_reply, name="message_reply"),
    path("automacoes/", views.automations, name="automations"),
    path("automacoes/<int:pk>/", views.automations, name="automation_edit"),
    path("respostas-rapidas/", views.quick_replies, name="quick_replies"),
]
