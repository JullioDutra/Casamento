"""
Geração do payload PIX no padrão "Copia e Cola" (BR Code / EMV) e do
QR Code correspondente, para que cada presente da lista gere um QR Code
PIX real e escaneável — em vez do desenho estático de exemplo.
"""
import base64
import io
import re
import unicodedata

import qrcode


def _crc16_ccitt(payload: str) -> str:
    """Calcula o CRC16-CCITT (polinômio 0x1021) exigido no final do payload PIX."""
    polinomio = 0x1021
    resultado = 0xFFFF
    for byte in payload.encode("utf-8"):
        resultado ^= byte << 8
        for _ in range(8):
            if resultado & 0x8000:
                resultado = ((resultado << 1) ^ polinomio) & 0xFFFF
            else:
                resultado = (resultado << 1) & 0xFFFF
    return format(resultado, "04X")


def _campo(id_: str, valor: str) -> str:
    """Formata um campo no padrão TLV (ID + tamanho com 2 dígitos + valor) do EMV."""
    tamanho = str(len(valor)).zfill(2)
    return f"{id_}{tamanho}{valor}"


def _texto_pix(texto: str, limite: int) -> str:
    """
    Deixa o texto no formato aceito pelos bancos: sem acentos, só letras,
    números, espaço, ponto e hífen, em maiúsculas. Acentos quebram o QR Code,
    porque o tamanho de cada campo é contado em bytes e "á" ocupa 2.
    """
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    texto = re.sub(r"[^A-Za-z0-9 .\-]", "", texto)
    return " ".join(texto.split()).upper()[:limite]


def _cpf_valido(digitos: str) -> bool:
    if len(digitos) != 11 or digitos == digitos[0] * 11:
        return False
    numeros = [int(d) for d in digitos]
    for tamanho in (9, 10):
        soma = sum(n * peso for n, peso in zip(numeros[:tamanho], range(tamanho + 1, 1, -1)))
        if (soma * 10 % 11) % 10 != numeros[tamanho]:
            return False
    return True


def normalizar_chave_pix(chave: str) -> str:
    """
    Coloca a chave no formato que o PIX exige: CPF/CNPJ só com números,
    telefone como +55DDDNUMERO, e-mail e chave aleatória em minúsculas.
    Aceita a chave digitada com pontos, traços, parênteses ou espaços.
    """
    chave = (chave or "").strip()
    if "@" in chave:
        return chave.lower()
    if re.fullmatch(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", chave):
        return chave.lower()
    digitos = re.sub(r"\D", "", chave)
    if chave.startswith("+"):
        return "+" + digitos
    if len(digitos) == 14:  # CNPJ
        return digitos
    parece_telefone = bool(re.search(r"[()\s]", chave))
    if len(digitos) == 11 and _cpf_valido(digitos) and not parece_telefone:
        return digitos
    if len(digitos) in (10, 11):  # telefone com DDD
        return "+55" + digitos
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        return "+" + digitos
    return chave


def gerar_payload_pix(chave: str, nome_recebedor: str, cidade: str, valor=None,
                       descricao: str = "", txid: str = "***") -> str:
    """
    Monta a string "Copia e Cola" do PIX (BR Code) seguindo o padrão do Banco
    Central. Se `valor` for None, o QR Code fica sem valor fixo (o pagador
    digita o valor no app do banco) — útil para presentes de "Valor Livre".
    """
    nome_recebedor = _texto_pix(nome_recebedor, 25) or "NOIVOS"
    cidade = _texto_pix(cidade, 15) or "BRASIL"
    descricao = _texto_pix(descricao, 40)
    txid = re.sub(r"[^A-Za-z0-9*]", "", txid or "")[:25] or "***"

    gui = _campo("00", "BR.GOV.BCB.PIX")
    chave_campo = _campo("01", normalizar_chave_pix(chave))
    info_adicional = _campo("02", descricao) if descricao else ""
    merchant_account_info = _campo("26", gui + chave_campo + info_adicional)

    payload = (
        _campo("00", "01")           # Payload Format Indicator
        + _campo("01", "11")          # Point of Initiation Method (11 = estático/reutilizável)
        + merchant_account_info       # Dados da chave PIX
        + _campo("52", "0000")        # Merchant Category Code
        + _campo("53", "986")         # Moeda: Real (BRL)
    )
    if valor is not None:
        payload += _campo("54", f"{float(valor):.2f}")
    payload += (
        _campo("58", "BR")
        + _campo("59", nome_recebedor)
        + _campo("60", cidade)
        + _campo("62", _campo("05", txid))
    )
    payload += "6304"  # ID + tamanho do CRC (o valor do CRC é calculado abaixo)
    return payload + _crc16_ccitt(payload)


def gerar_qrcode_base64(payload: str) -> str:
    """Gera a imagem do QR Code a partir do payload e retorna como PNG em base64."""
    img = qrcode.make(payload, box_size=8, border=2)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")
