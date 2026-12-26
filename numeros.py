"""Noites e números de cada jogador, contados a partir das folhas gravadas.

Sem rede e sem banco. Não é o ranking do clube: aqui não há pontos por noite nem classificação.
"""
from conferencia import MESAS, chave


def anos(folhas):
    """Os anos que têm folha, do mais novo para o mais antigo."""
    return sorted({f["data"][:4] for f in folhas}, reverse=True)


def resumir(folhas):
    """Recebe as folhas gravadas, com o nome atual de cada jogador no placar."""
    return {"jogadores": _jogadores(folhas), "noites": _noites(folhas)}


def _jogadores(folhas):
    jogadores = {}
    for folha in folhas:
        for p in folha["placar"]:
            j = jogadores.setdefault(p["membro_id"], {"nome": p["nome"], "noites": set(), "pontos": [], "vitorias": 0})
            j["noites"].add(folha["data"])
            j["pontos"].append(p["pontos"])
            j["vitorias"] += p["colocacao"] == 1  # no empate em primeiro, vale para os dois
    return [{
        "membro_id": membro_id, "nome": j["nome"], "noites": len(j["noites"]), "mesas": len(j["pontos"]),
        "vitorias": j["vitorias"], "media": round(sum(j["pontos"]) / len(j["pontos"]), 1),
    } for membro_id, j in sorted(jogadores.items(), key=lambda item: chave(item[1]["nome"]))]


def _noites(folhas):
    noites = {}
    for folha in sorted(folhas, key=lambda f: MESAS.index(f["mesa"])):
        noites.setdefault(folha["data"], []).append(folha)
    resultado = []
    for data in sorted(noites, reverse=True):
        sedes = {}
        for folha in noites[data]:
            sedes.setdefault(chave(folha["sede"]), folha["sede"])
        resultado.append({"data": data, "sedes": list(sedes.values()), "mesas": [
            {"id": f["id"], "mesa": f["mesa"], "placar": f["placar"]} for f in noites[data]]})
    return resultado
