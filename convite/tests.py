import binascii

from django.test import SimpleTestCase

from .pix import gerar_payload_pix, normalizar_chave_pix


def ler_campos(payload):
    """Lê o payload como um app de banco: tamanhos contados em bytes."""
    dados = payload.encode("utf-8")
    campos, i = {}, 0
    while i < len(dados):
        id_, tamanho = dados[i:i + 2].decode(), int(dados[i + 2:i + 4])
        campos[id_] = dados[i + 4:i + 4 + tamanho].decode("utf-8")
        i += 4 + tamanho
    return campos


class PixTests(SimpleTestCase):
    def test_cidade_com_acento_gera_payload_valido(self):
        payload = gerar_payload_pix("71336795158", "Gabriella Silva", "Anápolis", 400, "air frayer")
        self.assertEqual(len(payload), len(payload.encode("utf-8")))  # só ASCII
        campos = ler_campos(payload)
        self.assertEqual(campos["60"], "ANAPOLIS")
        self.assertEqual(campos["59"], "GABRIELLA SILVA")
        self.assertEqual(campos["54"], "400.00")
        self.assertEqual(ler_campos(campos["26"])["01"], "71336795158")
        crc = format(binascii.crc_hqx(payload[:-4].encode(), 0xFFFF), "04X")
        self.assertEqual(payload[-4:], crc)

    def test_normaliza_chaves(self):
        self.assertEqual(normalizar_chave_pix("713.367.951-58"), "71336795158")
        self.assertEqual(normalizar_chave_pix("(62) 99383-3321"), "+5562993833321")
        self.assertEqual(normalizar_chave_pix("62993833321"), "+5562993833321")
        self.assertEqual(normalizar_chave_pix("+55 62 99383-3321"), "+5562993833321")
        self.assertEqual(normalizar_chave_pix("Fulano@Gmail.com"), "fulano@gmail.com")
        self.assertEqual(normalizar_chave_pix("12.345.678/0001-90"), "12345678000190")
        aleatoria = "123E4567-E89B-12D3-A456-426614174000"
        self.assertEqual(normalizar_chave_pix(aleatoria), aleatoria.lower())

    def test_valor_livre_sem_campo_54(self):
        self.assertNotIn("54", ler_campos(gerar_payload_pix("71336795158", "Noivos", "Anápolis")))
