import difflib
import re
from io import BytesIO

from django.utils import timezone

from convite.models import RSVP

from .models import ConvidadoLista
from .utils import normalizar_nome


def pontuar_nomes(nome1, nome2):
    """
    Diz o quanto dois nomes (já normalizados) parecem ser da mesma pessoa, como
    (classe, semelhança). Classe 0 = não casa; 3 = nome igual; 2 = um nome
    contido no outro; 1 = só parecido (erro de digitação).

    "Contido" é por palavra inteira (aceitando abreviação no começo da palavra,
    ex: "ana carol" casa com "ana carolina silva"), para que "irene" não case
    com "mirene". "Parecido" exige a mesma inicial, para "almir" não casar
    com "valmiro".
    """
    if not nome1 or not nome2:
        return (0, 0)
    if nome1 == nome2:
        return (3, 1)
    parecido = difflib.SequenceMatcher(None, nome1, nome2).ratio()
    curto, longo = sorted((nome1.split(), nome2.split()), key=len)
    livres = list(longo)
    for palavra in curto:
        achada = next((p for p in livres if p.startswith(palavra)), None)
        if achada is None:
            break
        livres.remove(achada)
    else:
        return (2, parecido)
    if parecido > 0.8 and nome1[0] == nome2[0]:
        return (1, parecido)
    return (0, 0)


def casar_automaticamente(convidados, rsvps):
    """
    Liga cada confirmação do site a no máximo um convite (e cada convite a no
    máximo uma confirmação automática), escolhendo sempre os pares que mais
    combinam primeiro. Assim a mesma confirmação nunca conta em dois convites.
    Entre pares do mesmo tipo vale a confirmação mais recente, como antes.
    """
    pares = []
    for c in convidados:
        nome_c = normalizar_nome(c.nome)
        for r in rsvps:
            classe, parecido = pontuar_nomes(nome_c, normalizar_nome(r.nome_completo))
            if classe:
                pares.append(((classe, r.criado_em, parecido), c.pk, r))
    pares.sort(key=lambda p: p[0], reverse=True)

    casados, usados = {}, set()
    for _, convite_pk, r in pares:
        if convite_pk not in casados and r.pk not in usados:
            casados[convite_pk] = r
            usados.add(r.pk)
    return casados


def mesma_pessoa(a, b):
    """
    True se duas confirmações do site são da mesma pessoa que enviou de novo:
    nome completo igual, ou mesmo telefone com nome equivalente. Telefone igual
    com nomes diferentes não basta (casais e famílias usam o mesmo número).
    """
    nome_a, nome_b = normalizar_nome(a.nome_completo), normalizar_nome(b.nome_completo)
    menos_palavras = min(len(nome_a.split()), len(nome_b.split()))
    if nome_a == nome_b and menos_palavras >= 2:
        return True
    fone_a, fone_b = (re.sub(r"\D", "", r.telefone or "")[-11:] for r in (a, b))
    if len(fone_a) < 8 or fone_a != fone_b:
        return False
    return nome_a == nome_b or (menos_palavras >= 2 and pontuar_nomes(nome_a, nome_b)[0] == 2)


def achar_repetidas(rsvps):
    """
    Retorna {pk da repetida: confirmação que vale no lugar dela}. Vale primeiro
    a vinculada à mão a um convite, depois a que está livre para casar pelo
    nome e por último a desligada; entre iguais, a mais recente. As vinculadas
    à mão nunca são repetidas: foi uma escolha dos noivos.
    """
    def prioridade(r):
        vinculo = getattr(r, "vinculo", None)
        if vinculo is None:
            return 1
        return 2 if vinculo.convidado_id else 0

    validas, repetidas = [], {}
    for r in sorted(rsvps, key=lambda r: (prioridade(r), r.criado_em), reverse=True):
        original = next((v for v in validas if mesma_pessoa(v, r)), None)
        if original and prioridade(r) < 2:
            repetidas[r.pk] = original
        else:
            validas.append(r)
    return repetidas


def montar_lista():
    """
    Cruza a lista mestre com os RSVPs do site. Cada convite recebe:
    o RSVP que bate pelo nome, mais os RSVPs vinculados manualmente.
    Confirmações repetidas da mesma pessoa ficam de fora.
    Retorna (linhas, rsvps_sem_vinculo).
    """
    rsvps = list(RSVP.objects.select_related("vinculo").order_by("-criado_em"))
    repetidas = achar_repetidas(rsvps)
    rsvps = [r for r in rsvps if r.pk not in repetidas]
    vinculados = {}
    livres = []
    sem_convite = []
    for r in rsvps:
        vinculo = getattr(r, "vinculo", None)
        if vinculo is None:
            livres.append(r)
        elif vinculo.convidado_id is None:
            sem_convite.append(r)  # desligada à mão: não casa sozinha de novo
        else:
            vinculados.setdefault(vinculo.convidado_id, []).append(r)

    convidados = list(ConvidadoLista.objects.all())
    automaticos = casar_automaticamente(convidados, livres)

    linhas = []
    for c in convidados:
        auto = automaticos.get(c.pk)
        extras = vinculados.get(c.pk, [])
        rsvps_c = ([auto] if auto else []) + extras

        confirmado = c.confirmado_manual or bool(rsvps_c) or c.confirmados_extra > 0
        if rsvps_c:
            qtd = sum(r.quantidade_convidados for r in rsvps_c)
        else:
            qtd = c.quantidade_esperada if c.confirmado_manual else 0
        qtd += c.confirmados_extra

        linhas.append({
            "obj": c,
            "confirmado": confirmado,
            "rsvp": auto or (extras[0] if extras else None),
            "rsvps_vinculados": extras,
            "rsvps_todos": rsvps_c,
            "qtd_confirmada": qtd,
            "qtd_final": qtd if confirmado else c.quantidade_esperada,
            "faltam": max(c.quantidade_esperada - qtd, 0) if confirmado else c.quantidade_esperada,
        })

    usados = {r.pk for r in automaticos.values()}
    sem_vinculo = sem_convite + [r for r in livres if r.pk not in usados]
    return linhas, sem_vinculo


def gerar_pdf(linhas, sem_vinculo):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    vinho = colors.HexColor("#8A1538")
    estilos = getSampleStyleSheet()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm,
                            title="Relatório de confirmações")

    confirmados = [l for l in linhas if l["confirmado"]]
    pendentes = [l for l in linhas if not l["confirmado"]]
    pessoas_conf = sum(l["qtd_confirmada"] for l in confirmados)
    pessoas_esp = sum(l["obj"].quantidade_esperada for l in linhas)
    pessoas_faltam = sum(l["faltam"] for l in linhas)

    def tabela(dados, larguras):
        t = Table(dados, colWidths=larguras, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), vinho),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("VALIGN", (0, 0), (-1, -1), 'MIDDLE'),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7F4F2")]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6D3D1")),
        ]))
        return t

    def p(texto):
        return Paragraph(texto.replace("&", "&amp;").replace("<", "&lt;"), estilos["BodyText"])

    el = [
        Paragraph("Relatório de Confirmações — Casamento", estilos["Title"]),
        Paragraph(f"Gerado em {timezone.localtime().strftime('%d/%m/%Y %H:%M')}", estilos["Normal"]),
        Spacer(1, 0.4 * cm),
        tabela([
            ["Convites", "Conf.", "Pendentes",
             "Esperadas", "Confirmadas", "Faltam"],
            [len(linhas), len(confirmados), len(pendentes), pessoas_esp, pessoas_conf, pessoas_faltam],
        ], [2.9 * cm] * 6),
        Spacer(1, 0.6 * cm),
        Paragraph(f"Confirmados ({len(confirmados)} convites / {pessoas_conf} pessoas)", estilos["Heading2"]),
    ]

    dados = [["Convite", "Grupo", "Confirmadas", "Esperadas", "Faltam", "Quem confirmou"]]
    for l in sorted(confirmados, key=lambda x: x["obj"].nome):
        quem = []
        if l["obj"].confirmado_manual:
            quem.append("manual")
        if l["obj"].confirmados_extra:
            quem.append(f"+{l['obj'].confirmados_extra} pelos noivos")
        quem += [f"{r.nome_completo} ({r.quantidade_convidados})" for r in l["rsvps_todos"]]
        dados.append([p(l["obj"].nome), p(l["obj"].grupo or "—"), l["qtd_confirmada"],
                      l["obj"].quantidade_esperada, l["faltam"], p(", ".join(quem))])
    if len(dados) == 1:
        dados.append(["Nenhum", "", "", "", "", ""])
    el.append(tabela(dados, [4.2 * cm, 2.8 * cm, 1.9 * cm, 1.8 * cm, 1.4 * cm, 5.9 * cm]))

    el += [Spacer(1, 0.6 * cm),
           Paragraph(f"Faltam confirmar ({len(pendentes)} convites / "
                     f"{sum(l['obj'].quantidade_esperada for l in pendentes)} pessoas)", estilos["Heading2"])]
    dados = [["Convite", "Grupo", "Telefone", "Pessoas"]]
    for l in sorted(pendentes, key=lambda x: x["obj"].nome):
        dados.append([p(l["obj"].nome), p(l["obj"].grupo or "—"), l["obj"].telefone or "—",
                      l["obj"].quantidade_esperada])
    if len(dados) == 1:
        dados.append(["Todos confirmaram", "", "", ""])
    el.append(tabela(dados, [7 * cm, 4.5 * cm, 3.5 * cm, 2 * cm]))

    if sem_vinculo:
        el += [Spacer(1, 0.6 * cm),
               Paragraph(f"Confirmações do site sem vínculo na lista ({len(sem_vinculo)})", estilos["Heading2"])]
        dados = [["Nome informado", "Telefone", "Pessoas"]]
        for r in sem_vinculo:
            dados.append([p(r.nome_completo), r.telefone or "—", r.quantidade_convidados])
        el.append(tabela(dados, [9 * cm, 5 * cm, 3 * cm]))

    doc.build(el)
    return buf.getvalue()
