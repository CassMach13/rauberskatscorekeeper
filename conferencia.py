"""Contas e avisos de uma folha de papel do clube.

Sem rede e sem banco: recebe a folha e devolve o que fecha, o que não fecha e o placar.
Os totais escritos no papel nunca são alterados aqui. Cada linha é comparada com o total
escrito antes dela, para um erro não gerar aviso em todas as seguintes.
"""
import itertools
import unicodedata
from collections import Counter
from datetime import date

CENTAVOS_POR_PONTO = 5
MESAS = ["Mesa 1", "Mesa 2", "Mesa 3", "Mesa 4",
         "Mesa Campeã", "Mesa Segundos", "Mesa Terceiros", "Mesa Perdedora"]
VALORES_DURCHMARSCH = {120, 240, 480, 960}
# B: Bock. BR: Ramsch em dobro na rodada de Bock, quando ninguém assume o jogo.
# R: Ramsch. G: Grand Hand na rodada de Ramsch. None: não informado.
TIPOS = {"B", "BR", "R", "G", None}
RODADA_DE_BOCK = {"B", "BR"}
RESOLUCOES = {"refeito", "aceito", None}
MAX_LINHAS = 300
MAX_PONTOS = 99_999
MAX_TEXTO = 80


class FolhaInvalida(ValueError):
    """O que veio da tela não tem o formato de uma folha. A mensagem é para o usuário."""


def rodada_da_mesa(mesa):
    """As mesas numeradas são da primeira rodada; as montadas pela colocação, da segunda."""
    return 1 if MESAS.index(mesa) < 4 else 2


def chave(texto):
    """Compara textos sem ligar para acento, maiúscula ou espaço sobrando."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


# --- Validação -------------------------------------------------------------

def _dicionario(valor, nome):
    if not isinstance(valor, dict):
        raise FolhaInvalida(f"{nome} em formato inválido.")
    return valor


def _lista(valor, nome, maximo):
    if not isinstance(valor, list):
        raise FolhaInvalida(f"{nome} em formato inválido.")
    if len(valor) > maximo:
        raise FolhaInvalida(f"{nome}: o máximo é {maximo}.")
    return valor


def texto_limpo(valor, nome):
    if valor is None:
        return ""
    if not isinstance(valor, str):
        raise FolhaInvalida(f"{nome} em formato inválido.")
    limpo = " ".join(valor.split())
    if len(limpo) > MAX_TEXTO:
        raise FolhaInvalida(f"{nome}: o máximo é {MAX_TEXTO} letras.")
    return limpo


def _inteiro(valor, nome, vazio=None, maximo=MAX_PONTOS):
    if valor is None:
        return vazio
    if isinstance(valor, bool) or not isinstance(valor, int) or abs(valor) > maximo:
        raise FolhaInvalida(f"{nome}: use um número inteiro de até {maximo}.")
    return valor


def _opcao(valor, nome, opcoes):
    if isinstance(valor, (dict, list)) or valor not in opcoes:
        raise FolhaInvalida(f"{nome}: opção desconhecida.")
    return valor


def _data(valor):
    limpa = texto_limpo(valor, "Data")
    if limpa:
        try:
            if date.fromisoformat(limpa).isoformat() != limpa:
                raise ValueError
        except ValueError:
            raise FolhaInvalida("Data inválida.") from None
    return limpa


def _jogador(valor):
    dados = _dicionario(valor, "Jogador")
    return {
        "membro_id": texto_limpo(dados.get("membro_id"), "Membro") or None,
        "escrito": texto_limpo(dados.get("escrito"), "Nome"),
        "inicial": _inteiro(dados.get("inicial"), "Total inicial", vazio=0),
        "final": _inteiro(dados.get("final"), "Pontos finais"),
        "caixa_escrita": _inteiro(dados.get("caixa_escrita"), "Caixa", maximo=10_000_000),
    }


def _linha(valor, numero, num_jogadores):
    nome = f"Linha {numero}"
    dados = _dicionario(valor, nome)
    jogadas = []
    for jogada in _lista(dados.get("jogadas", []), nome, num_jogadores):
        jogada = _dicionario(jogada, nome)
        indice = _inteiro(jogada.get("jogador"), nome)
        if indice is None or not 0 <= indice < num_jogadores:
            raise FolhaInvalida(f"{nome}: jogador desconhecido.")
        jogadas.append({"jogador": indice, "total": _inteiro(jogada.get("total"), nome)})
    if len({j["jogador"] for j in jogadas}) != len(jogadas):
        raise FolhaInvalida(f"{nome}: o mesmo jogador aparece duas vezes.")
    return {
        "tipo": _opcao(dados.get("tipo"), nome, TIPOS),
        "valor": _inteiro(dados.get("valor"), nome),
        "jogadas": jogadas,
        "resolucao": _opcao(dados.get("resolucao"), nome, RESOLUCOES),
    }


def validar(dados):
    """Devolve uma cópia limpa da folha. Levanta FolhaInvalida se o formato for inválido."""
    dados = _dicionario(dados, "Folha")
    modo = _opcao(dados.get("modo", "jogadas"), "Modo", {"jogadas", "placar"})
    jogadores = [_jogador(j) for j in _lista(dados.get("jogadores"), "Jogadores", 4)]
    if len(jogadores) < 3:
        raise FolhaInvalida("A mesa precisa ter 3 ou 4 jogadores.")
    linhas = [] if modo == "placar" else _lista(dados.get("linhas", []), "Jogadas", MAX_LINHAS)
    return {
        "origem": _opcao(dados.get("origem", "digitada"), "Origem", {"digitada", "foto", "partida"}),
        "partida_id": texto_limpo(dados.get("partida_id"), "Partida") or None,  # o jogo ao vivo de onde ela veio
        "modo": modo,
        "data": _data(dados.get("data")),
        "sede": texto_limpo(dados.get("sede"), "Sede"),
        "mesa": _opcao(dados.get("mesa") or "", "Mesa", {"", *MESAS}),
        "jogadores": jogadores,
        "linhas": [_linha(l, n, len(jogadores)) for n, l in enumerate(linhas, 1)],
    }


# --- Conferência -----------------------------------------------------------

def _pontos(valor):
    return f"−{-valor}" if valor < 0 else str(valor)


def _reais(centavos):
    return f"R$ {centavos // 100},{centavos % 100:02d}"


def _aviso(codigo, texto, bloqueia=False, sugestao=None, jogador=None):
    return {"codigo": codigo, "texto": texto, "bloqueia": bloqueia,
            "sugestao": sugestao, "jogador": jogador}


def _valor_improvavel(tipo, valor):
    if tipo is None or valor is None:
        return False
    if valor == 0:
        return True
    if tipo == "B":
        return valor % 2 != 0  # na rodada de Bock tudo vale em dobro
    if tipo == "BR":
        return valor % 2 != 0 or (valor > 0 and valor / 2 not in VALORES_DURCHMARSCH)
    if tipo == "G":
        return valor % 12 != 0
    return valor > 0 and valor not in VALORES_DURCHMARSCH


def _perda_sem_jogo_declarado(valor):
    """Verdadeiro se nenhum jogo declarado e perdido na rodada de Bock dá este valor.

    Sem a dobra do Bock, a perda é um múltiplo da base do naipe ou do Grand (24, múltiplo de 12)
    a partir de 3 vezes, ou um Null, que só dobra. Perder sem Hand dobra a perda.
    """
    if valor is None or valor >= 0 or valor % 2 != 0:
        return False
    perda = -valor // 2
    if any(perda % base == 0 and perda >= 3 * base for base in (9, 10, 11, 12)):
        return False
    while perda % 2 == 0 and perda not in (35, 46, 59):
        perda //= 2
    return perda not in (35, 46, 59)


def _conferir_linha(linha, numero, escritos, refeitos, origem):
    """Confere uma linha e avança os totais escritos e refeitos. Devolve (avisos, ressalvas)."""
    valor, resolucao, jogadas = linha["valor"], linha["resolucao"], linha["jogadas"]
    aceito = resolucao == "aceito"
    avisos, ressalvas = [], []

    if not jogadas:
        falta = "Falta dizer quem jogou." if valor is not None else "Falta dizer quem jogou e o valor."
        avisos.append(_aviso("sem_dono", falta, bloqueia=not aceito))
        if aceito:
            jogo = f"jogo de {_pontos(valor)}" if valor is not None else "jogo sem valor"
            ressalvas.append(f"Linha {numero}: {jogo} sem dono, não somado para ninguém.")
    elif valor is None:
        sugestao = next((j["total"] - escritos[j["jogador"]] for j in jogadas if j["total"] is not None), None)
        texto = "Falta o valor do jogo."
        if sugestao is not None:
            texto += f" Pelos totais, seria {_pontos(sugestao)}."
        avisos.append(_aviso("sem_valor", texto, bloqueia=not aceito, sugestao=sugestao))
        if aceito:
            ressalvas.append(f"Linha {numero}: jogo sem valor anotado.")

    for jogada in jogadas:
        quem, total = jogada["jogador"], jogada["total"]
        anterior = escritos[quem]
        diferenca = total - anterior if total is not None else 0
        if valor is None:
            refeitos[quem] += diferenca
            escritos[quem] += diferenca
            continue
        esperado = anterior + valor
        if total is None:
            if origem == "foto":
                avisos.append(_aviso("sem_total", f"O total não está escrito. A conta dá {_pontos(esperado)}.",
                                     sugestao=esperado, jogador=quem))
            total = esperado
        elif total != esperado:
            avisos.append(_aviso(
                "soma", f"No papel está {_pontos(total)}, mas a conta dá {_pontos(esperado)}.",
                bloqueia=resolucao is None, sugestao=esperado, jogador=quem))
            if aceito:
                ressalvas.append(f"Linha {numero}: mantido o total do papel, {_pontos(total)}; "
                                 f"a conta dá {_pontos(esperado)}.")
        refeitos[quem] += (total - anterior) if aceito else valor
        escritos[quem] = total

    if linha["tipo"] is None:
        avisos.append(_aviso("sem_tipo", "Falta dizer se foi Bock, Ramsch ou Grand Hand."))
    if _valor_improvavel(linha["tipo"], valor):
        avisos.append(_aviso("valor_improvavel", f"{_pontos(valor)} não é um valor comum para este jogo. Confira."))
    if linha["tipo"] == "B" and _perda_sem_jogo_declarado(valor):
        avisos.append(_aviso("ramsch_em_bock", f"Nenhum jogo declarado e perdido dá {_pontos(valor)}. "
                                               "Foi um Ramsch na rodada de Bock?"))
    return avisos, ressalvas


def _bloco_fora_de_medida(bloco, num_jogadores, pode_faltar):
    """Confere se o bloco tem uma jogada por jogador, sem contar os Grand Hand.

    Quem perde 3 Ramsch no bloco pode pedir mais uma rodada de Ramsch antes do próximo Bock.
    """
    na_rodada, derrotas = 0, Counter()
    for linha in bloco:
        if linha["tipo"] == "G":
            continue
        if na_rodada == num_jogadores:
            if max(derrotas.values(), default=0) < 3:
                return True
            na_rodada, derrotas = 0, Counter()
        na_rodada += 1
        if linha["tipo"] == "R" and (linha["valor"] or 0) < 0:
            derrotas.update(j["jogador"] for j in linha["jogadas"])
    return na_rodada < num_jogadores and not pode_faltar


def _avisos_de_bloco(linhas, num_jogadores, continuacao):
    """Procura linha pulada ou repetida. Devolve {posição da primeira linha do bloco: aviso}."""
    if any(l["tipo"] is None for l in linhas):
        return {}
    avisos, inicio = {}, 0
    blocos = [(eh_bock, list(g)) for eh_bock, g in itertools.groupby(linhas, key=lambda l: l["tipo"] in RODADA_DE_BOCK)]
    for n, (eh_bock, bloco) in enumerate(blocos):
        pode_faltar = n == len(blocos) - 1 or (n == 0 and continuacao)
        if _bloco_fora_de_medida(bloco, num_jogadores, pode_faltar):
            nome = "Bock" if eh_bock else "Ramsch"
            quantas = sum(l["tipo"] != "G" for l in bloco)
            avisos[inicio] = _aviso("bloco", f"Este bloco de {nome} tem {quantas} "
                                             f"{'jogada' if quantas == 1 else 'jogadas'} em vez de "
                                             f"{num_jogadores}. Veja se falta ou sobra uma linha.")
        inicio += len(bloco)
    return avisos


def _placar(pontos):
    melhor = max(pontos)
    ordem = sorted(range(len(pontos)), key=lambda i: -pontos[i])
    return [{"jogador": i, "pontos": pontos[i],
             "colocacao": 1 + sum(p > pontos[i] for p in pontos),
             "caixa": (melhor - pontos[i]) * CENTAVOS_POR_PONTO} for i in ordem]


def _avisos_gerais(folha, placar, hoje):
    avisos = []
    if not folha["data"]:
        avisos.append(_aviso("sem_data", "Falta a data.", bloqueia=True))
    elif folha["data"] > hoje:
        avisos.append(_aviso("data_futura", "A data ainda não chegou. Confira o dia e o ano."))
    if not folha["sede"]:
        avisos.append(_aviso("sem_sede", "Falta a sede.", bloqueia=True))
    if not folha["mesa"]:
        avisos.append(_aviso("sem_mesa", "Falta a mesa.", bloqueia=True))

    vistos = set()
    for i, jogador in enumerate(folha["jogadores"]):
        membro = jogador["membro_id"]
        if membro is None:
            avisos.append(_aviso("sem_membro", "Falta escolher um jogador.", bloqueia=True, jogador=i))
        elif membro in vistos:
            avisos.append(_aviso("membro_repetido", "A mesma pessoa está em duas colunas.",
                                 bloqueia=True, jogador=i))
        vistos.add(membro)

    if folha["modo"] == "placar":
        for i, jogador in enumerate(folha["jogadores"]):
            if jogador["final"] is None:
                avisos.append(_aviso("sem_placar", "Faltam os pontos finais.", bloqueia=True, jogador=i))
    elif not folha["linhas"]:
        avisos.append(_aviso("sem_jogadas", "Falta digitar as jogadas.", bloqueia=True))

    for item in placar:
        escrita = folha["jogadores"][item["jogador"]]["caixa_escrita"]
        if escrita is not None and escrita != item["caixa"]:
            avisos.append(_aviso("caixa", f"Caixa no papel: {_reais(escrita)}. A conta dá {_reais(item['caixa'])}.",
                                 jogador=item["jogador"]))
    return avisos


def conferir(folha, hoje):
    """Confere uma folha já validada. `hoje` é a data atual no formato AAAA-MM-DD."""
    so_placar = folha["modo"] == "placar"
    iniciais = [0 if so_placar else j["inicial"] for j in folha["jogadores"]]
    continuacao = any(iniciais)
    escritos, refeitos = list(iniciais), list(iniciais)
    linhas, ressalvas = [], []

    for numero, linha in enumerate(folha["linhas"], 1):
        avisos, novas = _conferir_linha(linha, numero, escritos, refeitos, folha["origem"])
        linhas.append({"avisos": avisos, "totais": list(refeitos)})
        ressalvas += novas
    for posicao, aviso in _avisos_de_bloco(folha["linhas"], len(iniciais), continuacao).items():
        linhas[posicao]["avisos"].append(aviso)

    if so_placar:
        refeitos = [j["final"] or 0 for j in folha["jogadores"]]
    placar = _placar(refeitos)
    gerais = _avisos_gerais(folha, placar, hoje)

    problemas = sum(any(a["codigo"] in ("soma", "sem_dono", "sem_valor", "sem_total") for a in l["avisos"])
                    for l in linhas)
    return {
        "linhas": linhas,
        "avisos": gerais,
        "placar": placar,
        "caixa_total": sum(p["caixa"] for p in placar),
        "pendencias": (sum(any(a["bloqueia"] for a in l["avisos"]) for l in linhas)
                       + sum(a["bloqueia"] for a in gerais)),
        "conforme": not (problemas >= 3 and problemas * 10 > len(linhas)),
        "ressalvas": ressalvas,
        "inicio_nao_registrado": continuacao,
    }
