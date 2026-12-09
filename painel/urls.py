from django.contrib.auth import views as auth_views
from django.urls import path

from . import api, views

app_name = "painel"

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="painel/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(next_page="painel:login"), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("upload/", views.upload_planilha, name="upload_planilha"),
    path("modelo-planilha/", views.baixar_modelo_planilha, name="modelo_planilha"),
    path("convidado/adicionar/", views.adicionar_convidado, name="adicionar_convidado"),
    path("convidado/<int:pk>/alternar/", views.alternar_confirmado, name="alternar_confirmado"),
    path("convidado/<int:pk>/confirmar-restante/", views.confirmar_restante, name="confirmar_restante"),
    path("convidado/<int:pk>/desfazer-restante/", views.desfazer_restante, name="desfazer_restante"),
    path("convidado/<int:pk>/excluir/", views.excluir_convidado, name="excluir_convidado"),
    path("relatorio-pdf/", views.relatorio_pdf, name="relatorio_pdf"),
    path("rsvp/<int:pk>/vincular/", views.vincular_rsvp, name="vincular_rsvp"),
    path("rsvp/<int:pk>/quantidade/", views.rsvp_quantidade, name="rsvp_quantidade"),
    path("rsvp/<int:pk>/desvincular/", views.desvincular_rsvp, name="desvincular_rsvp"),
    path("adicionar-presente/", views.adicionar_presente, name="adicionar_presente"),
    path("presente/<int:pk>/alternar/", views.alternar_presente, name="alternar_presente"),
    path("presente/<int:pk>/excluir/", views.excluir_presente, name="excluir_presente"),
    path("lista/adicionar/", views.lista_adicionar, name="lista_adicionar"),
    path("lista/<int:pk>/confirmados/", views.lista_confirmados, name="lista_confirmados"),
    path("lista/<int:pk>/esperados/", views.lista_esperados, name="lista_esperados"),
    path("lista/<int:pk>/excluir/", views.lista_excluir, name="lista_excluir"),
    path("api/resumo/", api.api_resumo, name="api_resumo"),
    path("api/convidados/", api.api_convidados, name="api_convidados"),
    path("api/convidados/<int:pk>/", api.api_convidado, name="api_convidado"),
    path("api/confirmacoes/", api.api_confirmacoes, name="api_confirmacoes"),
]
