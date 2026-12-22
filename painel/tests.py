import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from convite.models import RSVP

from .models import ConvidadoLista, VinculoRSVP


class VinculoERelatorioTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create(username="admin"))
        self.mae = ConvidadoLista.objects.create(nome="Maria Souza", quantidade_esperada=5)
        ConvidadoLista.objects.create(nome="Pedro Pendente", quantidade_esperada=2)
        RSVP.objects.create(nome_completo="Maria Souza", telefone="1", quantidade_convidados=2)
        self.filha = RSVP.objects.create(nome_completo="Joana Filha", telefone="2", quantidade_convidados=1)

    def test_rsvp_sem_vinculo_e_vinculo_conta_no_convite(self):
        r = self.client.get(reverse("painel:dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x.pk for x in r.context["rsvps_sem_vinculo"]], [self.filha.pk])
        self.assertEqual(r.context["total_pessoas_confirmadas"], 2)

        self.client.post(reverse("painel:vincular_rsvp", args=[self.filha.pk]), {"convidado": self.mae.pk})
        r = self.client.get(reverse("painel:dashboard"))
        self.assertEqual(r.context["total_pessoas_confirmadas"], 3)
        self.assertEqual(r.context["total_pessoas_faltando"], 2 + 2)  # 5-3 da Maria + 2 do Pedro
        self.assertEqual(list(r.context["rsvps_sem_vinculo"]), [])

        self.client.post(reverse("painel:desvincular_rsvp", args=[self.filha.pk]))
        self.assertIsNone(VinculoRSVP.objects.get(rsvp=self.filha).convidado)  # fica "sem convite"

    def test_pdf(self):
        VinculoRSVP.objects.create(rsvp=self.filha, convidado=self.mae)
        r = self.client.get(reverse("painel:relatorio_pdf"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_confirmar_restante_e_desfazer(self):
        VinculoRSVP.objects.create(rsvp=self.filha, convidado=self.mae)  # Maria: 2 + 1 de 5
        self.client.post(reverse("painel:confirmar_restante", args=[self.mae.pk]))
        self.mae.refresh_from_db()
        self.assertEqual(self.mae.confirmados_extra, 2)
        r = self.client.get(reverse("painel:dashboard"))
        self.assertEqual(r.context["total_pessoas_confirmadas"], 5)
        self.assertEqual(r.context["total_pessoas_faltando"], 2)  # só o Pedro

        self.client.post(reverse("painel:desfazer_restante", args=[self.mae.pk]))
        self.mae.refresh_from_db()
        self.assertEqual(self.mae.confirmados_extra, 0)


@override_settings(PAINEL_API_TOKEN="segredo", PAINEL_WEBHOOK_URL="")
class ApiTests(TestCase):
    auth = {"HTTP_AUTHORIZATION": "Bearer segredo"}

    def setUp(self):
        self.mae = ConvidadoLista.objects.create(nome="Maria Souza", quantidade_esperada=5)
        RSVP.objects.create(nome_completo="Maria Souza", telefone="1", quantidade_convidados=2)

    def test_token_obrigatorio(self):
        self.assertEqual(self.client.get(reverse("painel:api_resumo")).status_code, 401)
        r = self.client.get(reverse("painel:api_resumo"), HTTP_AUTHORIZATION="Bearer errado")
        self.assertEqual(r.status_code, 401)

    @override_settings(PAINEL_API_TOKEN="")
    def test_api_desativada_sem_token(self):
        self.assertEqual(self.client.get(reverse("painel:api_resumo"), **self.auth).status_code, 503)

    def test_resumo(self):
        r = self.client.get(reverse("painel:api_resumo"), **self.auth).json()
        self.assertEqual(r["pessoas_confirmadas"], 2)
        self.assertEqual(r["pessoas_faltando"], 3)

    def test_adicionar_listar_remover(self):
        r = self.client.post(reverse("painel:api_convidados"), {"nome": "Novo", "quantidade_esperada": 3},
                             content_type="application/json", **self.auth)
        self.assertEqual(r.status_code, 201)
        novo = r.json()["id"]
        pend = self.client.get(reverse("painel:api_convidados") + "?status=pendentes", **self.auth).json()
        self.assertEqual([c["nome"] for c in pend["convidados"]], ["Novo"])
        self.assertEqual(self.client.delete(reverse("painel:api_convidado", args=[novo]), **self.auth).status_code, 200)
        self.assertFalse(ConvidadoLista.objects.filter(pk=novo).exists())

    def test_nome_obrigatorio(self):
        r = self.client.post(reverse("painel:api_convidados"), {}, content_type="application/json", **self.auth)
        self.assertEqual(r.status_code, 400)

    def test_webhook_ao_confirmar(self):
        with override_settings(PAINEL_WEBHOOK_URL="https://bot.exemplo/aviso"), \
                mock.patch("painel.signals._enviar") as enviar, \
                mock.patch("painel.signals.threading.Thread", side_effect=lambda target, args, daemon: mock.Mock(start=lambda: target(*args))), \
                self.captureOnCommitCallbacks(execute=True):
            ConvidadoLista.objects.create(nome="Pedro Lima", quantidade_esperada=3)
            RSVP.objects.create(nome_completo="Pedro Lima", telefone="2", quantidade_convidados=1)
        url, corpo = enviar.call_args.args
        dados = json.loads(corpo)
        self.assertEqual(url, "https://bot.exemplo/aviso")
        self.assertEqual(dados["evento"], "confirmacao")
        self.assertEqual(dados["confirmacao"]["nome"], "Pedro Lima")
        self.assertEqual(dados["convite"]["faltam"], 2)
        self.assertEqual(dados["resumo"]["pessoas_confirmadas"], 3)


class CheckListTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create(username="admin"))
        self.mae = ConvidadoLista.objects.create(nome="Maria Souza", quantidade_esperada=5)
        RSVP.objects.create(nome_completo="Maria Souza", telefone="1", quantidade_convidados=2)

    def post(self, rota, args=None, **dados):
        return self.client.post(reverse(f"painel:{rota}", args=args), dados, content_type="application/json")

    def test_aba_renderiza_dados(self):
        r = self.client.get(reverse("painel:dashboard"))
        self.assertContains(r, 'id="aba-checklist"')
        self.assertEqual(r.context["lista_json"][0]["confirmados_site"], 2)

    def test_ajustar_confirmados_respeita_minimo_do_site(self):
        r = self.post("lista_confirmados", [self.mae.pk], confirmados=4).json()
        self.assertEqual(r["convidado"]["quantidade_confirmada"], 4)
        self.assertEqual(r["convidado"]["faltam"], 1)
        self.assertEqual(r["resumo"]["pessoas_confirmadas"], 4)

        r = self.post("lista_confirmados", [self.mae.pk], confirmados=0).json()
        self.assertEqual(r["convidado"]["quantidade_confirmada"], 2)  # o que veio do site fica

    def test_marcar_e_desmarcar_sem_site(self):
        pedro = ConvidadoLista.objects.create(nome="Pedro Lima", quantidade_esperada=3)
        r = self.post("lista_confirmados", [pedro.pk], confirmados=3).json()
        self.assertTrue(r["convidado"]["confirmado"])
        self.assertEqual(r["convidado"]["faltam"], 0)
        r = self.post("lista_confirmados", [pedro.pk], confirmados=0).json()
        self.assertFalse(r["convidado"]["confirmado"])

    def test_alterar_esperados(self):
        r = self.post("lista_esperados", [self.mae.pk], quantidade_esperada=3).json()
        self.assertEqual(r["convidado"]["faltam"], 1)

    def test_adicionar_ja_confirmado_e_excluir(self):
        r = self.post("lista_adicionar", nome="Tia Ana", quantidade_esperada=2, grupo="Família", confirmado=True)
        self.assertEqual(r.status_code, 200)
        novo = r.json()["convidado"]
        self.assertEqual((novo["quantidade_confirmada"], novo["grupo"]), (2, "Família"))
        self.assertEqual(self.post("lista_adicionar", nome=" ").status_code, 400)

        r = self.post("lista_excluir", [novo["id"]]).json()
        self.assertEqual(r["resumo"]["convites"], 1)

    def test_exige_login(self):
        self.client.logout()
        r = self.post("lista_confirmados", [self.mae.pk], confirmados=1)
        self.assertEqual(r.status_code, 302)

    def test_editar_quantidade_da_confirmacao_do_site(self):
        rsvp = RSVP.objects.get(nome_completo="Maria Souza")
        r = self.post("rsvp_quantidade", [rsvp.pk], quantidade=4).json()
        self.assertEqual(r["convidado"]["id"], self.mae.pk)
        self.assertEqual(r["convidado"]["quantidade_confirmada"], 4)
        self.assertEqual(r["resumo"]["pessoas_confirmadas"], 4)
        rsvp.refresh_from_db()
        self.assertEqual(rsvp.quantidade_convidados, 4)
        self.assertEqual(self.post("rsvp_quantidade", [rsvp.pk], quantidade="x").status_code, 400)

    def test_editar_confirmacao_sem_convite(self):
        solto = RSVP.objects.create(nome_completo="Fulano Sem Lista", telefone="9", quantidade_convidados=1)
        r = self.post("rsvp_quantidade", [solto.pk], quantidade=3).json()
        self.assertNotIn("convidado", r)
        solto.refresh_from_db()
        self.assertEqual(solto.quantidade_convidados, 3)


class CasamentoDeNomesTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create(username="admin"))

    def confirmados(self):
        r = self.client.get(reverse("painel:dashboard"))
        return {l["nome"]: l["quantidade_confirmada"] for l in r.context["lista_json"]}, r.context["lista_resumo"]

    def test_mesma_confirmacao_nao_conta_em_dois_convites(self):
        for nome, qtd in [("Ana Vitória", 4), ("Ana Vitória Barbosa", 2), ("Vitória", 4),
                          ("Leide Sara", 2), ("Sara", 2), ("Irene", 3), ("Mirene", 2)]:
            ConvidadoLista.objects.create(nome=nome, quantidade_esperada=qtd)
        for nome, qtd in [("Ana Vitória", 4), ("Leide Sara Silva Costa", 2), ("Mirene Firmino do Nascimento", 3)]:
            RSVP.objects.create(nome_completo=nome, telefone="1", quantidade_convidados=qtd)

        conf, resumo = self.confirmados()
        self.assertEqual(conf["Ana Vitória"], 4)        # nome igual ganha
        self.assertEqual(conf["Ana Vitória Barbosa"], 0)
        self.assertEqual(conf["Vitória"], 0)
        self.assertEqual(conf["Leide Sara"], 2)         # nome mais completo ganha
        self.assertEqual(conf["Sara"], 0)
        self.assertEqual(conf["Mirene"], 3)
        self.assertEqual(conf["Irene"], 0)              # "irene" não casa com "mirene"
        self.assertEqual(resumo["pessoas_confirmadas"], 4 + 2 + 3)

    def test_abreviacao_e_erro_de_digitacao(self):
        for nome in ["Ana Carol", "Fernardo", "Almir"]:
            ConvidadoLista.objects.create(nome=nome)
        for nome in ["Ana Carolina Morais", "Fernando", "Valmiro"]:
            RSVP.objects.create(nome_completo=nome, telefone="1")
        conf, _ = self.confirmados()
        self.assertEqual(conf["Ana Carol"], 1)
        self.assertEqual(conf["Fernardo"], 1)
        self.assertEqual(conf["Almir"], 0)

    def test_vinculo_manual_continua_valendo(self):
        irene = ConvidadoLista.objects.create(nome="Irene", quantidade_esperada=3)
        rsvp = RSVP.objects.create(nome_completo="Mirene Firmino", telefone="1", quantidade_convidados=3)
        VinculoRSVP.objects.create(rsvp=rsvp, convidado=irene)
        conf, _ = self.confirmados()
        self.assertEqual(conf["Irene"], 3)


class CorrigirVinculoTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create(username="admin"))
        self.irene = ConvidadoLista.objects.create(nome="Irene", quantidade_esperada=3)
        self.mirene = ConvidadoLista.objects.create(nome="Mirene", quantidade_esperada=3)
        self.rsvp = RSVP.objects.create(nome_completo="Irene Souza", telefone="1", quantidade_convidados=2)

    def confirmados(self):
        r = self.client.get(reverse("painel:dashboard"))
        return {l["nome"]: l["quantidade_confirmada"] for l in r.context["lista_json"]}, r

    def test_desfazer_casamento_automatico(self):
        conf, _ = self.confirmados()
        self.assertEqual(conf["Irene"], 2)  # casou sozinho

        r = self.client.post(reverse("painel:desvincular_rsvp", args=[self.rsvp.pk]), {}, content_type="application/json")
        self.assertEqual(r.json()["convidado"]["nome"], "Irene")
        self.assertEqual(r.json()["convidado"]["quantidade_confirmada"], 0)

        conf, resp = self.confirmados()
        self.assertEqual(conf["Irene"], 0)  # não volta a casar sozinho
        self.assertEqual([x.pk for x in resp.context["rsvps_sem_vinculo"]], [self.rsvp.pk])

    def test_trocar_de_convite_e_mostrar_convite_atual(self):
        _, resp = self.confirmados()
        atual = next(x for x in resp.context["rsvps"] if x.pk == self.rsvp.pk)
        self.assertEqual((atual.convite_atual, atual.vinculo_manual), (self.irene, False))

        self.client.post(reverse("painel:vincular_rsvp", args=[self.rsvp.pk]), {"convidado": self.mirene.pk})
        conf, resp = self.confirmados()
        self.assertEqual((conf["Irene"], conf["Mirene"]), (0, 2))
        atual = next(x for x in resp.context["rsvps"] if x.pk == self.rsvp.pk)
        self.assertEqual((atual.convite_atual, atual.vinculo_manual), (self.mirene, True))

    def test_nenhum_convite_pelo_select(self):
        self.client.post(reverse("painel:vincular_rsvp", args=[self.rsvp.pk]), {"convidado": "nenhum"})
        conf, resp = self.confirmados()
        self.assertEqual(conf["Irene"], 0)
        self.assertContains(resp, "Nenhum convite")


class ConfirmacaoRepetidaTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create(username="admin"))
        self.adriano = ConvidadoLista.objects.create(nome="Adriano", quantidade_esperada=4)
        self.antiga = self.confirmar("Adriano José A. Ferreira", "62900000001", 4)
        self.nova = self.confirmar("Adriano José A. Ferreira", "(62) 90000-0001", 4)

    def confirmar(self, nome, telefone, qtd=1):
        return RSVP.objects.create(nome_completo=nome, telefone=telefone, quantidade_convidados=qtd)

    def painel(self):
        r = self.client.get(reverse("painel:dashboard"))
        conf = {l["nome"]: l["quantidade_confirmada"] for l in r.context["lista_json"]}
        return conf, [x.pk for x in r.context["rsvps_sem_vinculo"]], r

    def test_repetida_nao_fica_pendente_nem_soma(self):
        conf, pendentes, r = self.painel()
        self.assertEqual((conf["Adriano"], pendentes), (4, []))
        self.assertContains(r, "Repetida: vale a de")

    def test_vincular_a_antiga_nao_conta_em_dobro(self):
        self.client.post(reverse("painel:vincular_rsvp", args=[self.antiga.pk]), {"convidado": self.adriano.pk})
        conf, pendentes, _ = self.painel()
        self.assertEqual((conf["Adriano"], pendentes), (4, []))

    def test_desligar_leva_as_repetidas_junto(self):
        self.client.post(reverse("painel:desvincular_rsvp", args=[self.nova.pk]))
        conf, pendentes, _ = self.painel()
        self.assertEqual((conf["Adriano"], pendentes), (0, [self.nova.pk]))

    def test_antiga_ja_desligada_some_dos_pendentes(self):
        VinculoRSVP.objects.create(rsvp=self.antiga, convidado=None)
        conf, pendentes, _ = self.painel()
        self.assertEqual((conf["Adriano"], pendentes), (4, []))

    def test_pessoas_diferentes_continuam_pendentes(self):
        outra = self.confirmar("Evelyn Santos", "62900000001")         # mesmo telefone, outra pessoa
        g1 = self.confirmar("Guilherme", "62900000002")
        g2 = self.confirmar("Guilherme", "62900000003")                # só o primeiro nome igual
        self.assertCountEqual(self.painel()[1], [outra.pk, g1.pk, g2.pk])
