"""Rotas da página "Folhas do clube": cadastro de membros, registro das folhas e números do ano."""
from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, request

from conferencia import FolhaInvalida, chave, conferir, rodada_da_mesa, texto_limpo, validar
from numeros import anos, resumir

SITUACOES_MEMBRO = {"ativo", "inativo", "visitante"}
MAX_APELIDOS = 20
MAX_VERSOES = 20
HORARIO_DE_BRASILIA = timezone(timedelta(hours=-3))


class Recusa(Exception):
    """Interrompe o pedido com uma mensagem para a tela."""

    def __init__(self, status, mensagem, **extra):
        super().__init__(mensagem)
        self.status = status
        self.corpo = {"error": mensagem, **extra}


def _corpo(obrigatorio=True):
    dados = request.get_json(silent=True)
    if isinstance(dados, dict):
        return dados
    if obrigatorio:
        raise Recusa(400, "Pedido em formato inválido.")
    return {}


def _ler_membro(dados):
    nome = texto_limpo(dados.get("nome"), "Nome")
    if not nome:
        raise Recusa(400, "O nome não pode ficar vazio.")
    apelidos = dados.get("apelidos", [])
    if not isinstance(apelidos, list) or len(apelidos) > MAX_APELIDOS:
        raise Recusa(400, f"Use uma lista de até {MAX_APELIDOS} apelidos.")
    unicos = {}
    for apelido in apelidos:
        limpo = texto_limpo(apelido, "Apelido")
        if limpo:
            unicos.setdefault(chave(limpo), limpo)
    situacao = dados.get("situacao", "ativo")
    if not isinstance(situacao, str) or situacao not in SITUACOES_MEMBRO:
        raise Recusa(400, "Situação desconhecida.")
    return {"nome": nome, "apelidos": list(unicos.values()), "situacao": situacao}


def _placar_com_nomes(placar, nomes):
    return [{**p, "nome": nomes.get(p["membro_id"], p["nome"])} for p in placar]


def _resumo(doc_id, dados, nomes):
    campos = ("situacao", "data", "sede", "mesa", "rodada", "ressalvas",
              "inicio_nao_registrado", "tem_jogadas", "revisao")
    return {"id": doc_id, **{c: dados[c] for c in campos},
            "partida_id": dados["folha"].get("partida_id"),
            "placar": _placar_com_nomes(dados["placar"], nomes)}


def _impressao_do_placar(placar):
    return sorted((p["membro_id"] or "", p["pontos"]) for p in placar)


def criar_rotas(obter_db):
    """`obter_db` é consultado a cada pedido, porque o banco pode não ter conectado."""
    rotas = Blueprint("folhas", __name__, url_prefix="/api")

    def colecao(nome):
        db = obter_db()
        if db is None:
            raise Recusa(503, "O banco de dados está fora do ar. Tente de novo em instantes.")
        return db.collection(nome)

    def ler_todos(nome):
        return {d.id: d.to_dict() for d in colecao(nome).stream()}

    def buscar_folha(folha_id):
        ref = colecao("resultados").document(folha_id)
        lido = ref.get()
        if not lido.exists:
            raise Recusa(404, "Folha não encontrada.")
        return ref, lido.to_dict()

    def nomes_dos_membros():
        return {i: m["nome"] for i, m in ler_todos("membros").items()}

    @rotas.errorhandler(Recusa)
    def recusado(erro):
        return jsonify(erro.corpo), erro.status

    @rotas.errorhandler(FolhaInvalida)
    def formato_invalido(erro):
        return jsonify({"error": str(erro)}), 400

    # --- Membros ---

    def exigir_nome_livre(nome, exceto=None):
        for membro_id, membro in ler_todos("membros").items():
            if membro_id != exceto and chave(membro["nome"]) == chave(nome):
                raise Recusa(409, f"Já existe um membro chamado {membro['nome']}.")

    @rotas.get("/membros")
    def listar_membros():
        membros = [{"id": i, **m} for i, m in ler_todos("membros").items()]
        return jsonify(sorted(membros, key=lambda m: chave(m["nome"])))

    @rotas.post("/membros")
    def criar_membro():
        membro = _ler_membro(_corpo())
        exigir_nome_livre(membro["nome"])
        _, ref = colecao("membros").add(membro)
        return jsonify({"id": ref.id, **membro}), 201

    @rotas.put("/membros/<membro_id>")
    def editar_membro(membro_id):
        membro = _ler_membro(_corpo())
        ref = colecao("membros").document(membro_id)
        if not ref.get().exists:
            raise Recusa(404, "Membro não encontrado.")
        exigir_nome_livre(membro["nome"], exceto=membro_id)
        ref.set(membro)
        return jsonify({"id": membro_id, **membro})

    # --- Folhas ---

    def ler_folha(dados):
        folha = validar(dados.get("folha"))
        hoje = datetime.now(HORARIO_DE_BRASILIA).date().isoformat()
        return folha, conferir(folha, hoje)

    def montar(folha, resultado, situacao):
        """O que fica no banco: a folha como foi digitada e o resultado pronto para o ranking."""
        nomes = nomes_dos_membros()
        placar = []
        for item in resultado["placar"]:
            jogador = folha["jogadores"][item["jogador"]]
            membro_id = jogador["membro_id"]
            if membro_id is not None and membro_id not in nomes:
                raise Recusa(400, "Um dos jogadores não está no cadastro de membros.")
            placar.append({
                "membro_id": membro_id, "nome": nomes.get(membro_id, jogador["escrito"]),
                "pontos": item["pontos"], "colocacao": item["colocacao"], "caixa": item["caixa"],
            })
        return {
            "folha": folha, "situacao": situacao, "placar": placar,
            "data": folha["data"], "sede": folha["sede"], "mesa": folha["mesa"],
            "rodada": rodada_da_mesa(folha["mesa"]) if folha["mesa"] else None,
            "ressalvas": resultado["ressalvas"],
            "inicio_nao_registrado": resultado["inicio_nao_registrado"],
            "tem_jogadas": folha["modo"] == "jogadas",
        }, nomes

    def exigir_inedita(novo, nomes, confirmada, exceto=None):
        """Avisa quando a folha parece já estar gravada: mesma partida ao vivo, mesa da noite ou placar."""
        if confirmada is True:
            return
        mesa = (novo["data"], chave(novo["sede"]), novo["mesa"])
        impressao = _impressao_do_placar(novo["placar"])
        partida_id = novo["folha"].get("partida_id")
        repetidas = [
            _resumo(i, d, nomes) for i, d in ler_todos("resultados").items()
            if i != exceto and d["situacao"] == "gravada"
            and ((d["data"], chave(d["sede"]), d["mesa"]) == mesa
                 or _impressao_do_placar(d["placar"]) == impressao
                 or (partida_id is not None and d["folha"].get("partida_id") == partida_id))
        ]
        if repetidas:
            raise Recusa(409, "Parece que esta partida já foi gravada.", repetidas=repetidas)

    def preparar(dados, exceto=None):
        situacao = dados.get("situacao")
        if situacao not in ("pendente", "gravada"):
            raise Recusa(400, "Situação desconhecida.")
        folha, resultado = ler_folha(dados)
        if situacao == "gravada" and resultado["pendencias"]:
            raise Recusa(422, "Ainda há pendências para resolver.", conferencia=resultado)
        novo, nomes = montar(folha, resultado, situacao)
        if situacao == "gravada":
            exigir_inedita(novo, nomes, dados.get("confirmar_repetida"), exceto)
        return novo, nomes

    @rotas.post("/folhas/conferir")
    def conferir_folha():
        return jsonify(ler_folha(_corpo())[1])

    @rotas.get("/folhas")
    def listar_folhas():
        nomes = nomes_dos_membros()
        folhas = [_resumo(i, d, nomes) for i, d in ler_todos("resultados").items()]
        return jsonify(sorted(folhas, key=lambda f: (f["data"], f["mesa"]), reverse=True))

    @rotas.post("/folhas")
    def criar_folha():
        novo, nomes = preparar(_corpo())
        agora = datetime.now(timezone.utc)
        novo.update(revisao=1, versoes=[], criado_em=agora, alterado_em=agora)
        _, ref = colecao("resultados").add(novo)
        return jsonify(_resumo(ref.id, novo, nomes)), 201

    @rotas.get("/folhas/<folha_id>")
    def abrir_folha(folha_id):
        _, dados = buscar_folha(folha_id)
        return jsonify({**_resumo(folha_id, dados, nomes_dos_membros()), "folha": dados["folha"]})

    @rotas.put("/folhas/<folha_id>")
    def corrigir_folha(folha_id):
        dados = _corpo()
        ref, atual = buscar_folha(folha_id)
        if atual["situacao"] == "excluida":
            raise Recusa(409, "Esta folha foi excluída. Restaure antes de corrigir.")
        if dados.get("revisao") != atual["revisao"]:
            raise Recusa(409, "Esta folha foi alterada em outro lugar. Abra de novo para ver a versão atual.")
        novo, nomes = preparar(dados, exceto=folha_id)
        agora = datetime.now(timezone.utc)
        versoes = atual["versoes"]
        if atual["situacao"] == "gravada":
            versoes = (versoes + [{"folha": atual["folha"], "alterado_em": atual["alterado_em"]}])[-MAX_VERSOES:]
        novo.update(revisao=atual["revisao"] + 1, versoes=versoes, alterado_em=agora)
        ref.update(novo)
        return jsonify(_resumo(folha_id, {**atual, **novo}, nomes))

    def mudar_situacao(folha_id, ref, atual, mudancas):
        mudancas = {**mudancas, "revisao": atual["revisao"] + 1, "alterado_em": datetime.now(timezone.utc)}
        ref.update(mudancas)
        return jsonify(_resumo(folha_id, {**atual, **mudancas}, nomes_dos_membros()))

    @rotas.post("/folhas/<folha_id>/excluir")
    def excluir_folha(folha_id):
        """Só esconde a folha: ela sai do ranking, mas pode ser restaurada."""
        ref, atual = buscar_folha(folha_id)
        if atual["situacao"] == "excluida":
            return jsonify(_resumo(folha_id, atual, nomes_dos_membros()))
        return mudar_situacao(folha_id, ref, atual,
                              {"situacao": "excluida", "situacao_anterior": atual["situacao"]})

    @rotas.post("/folhas/<folha_id>/restaurar")
    def restaurar_folha(folha_id):
        confirmada = _corpo(obrigatorio=False).get("confirmar_repetida")
        ref, atual = buscar_folha(folha_id)
        if atual["situacao"] != "excluida":
            return jsonify(_resumo(folha_id, atual, nomes_dos_membros()))
        if atual["situacao_anterior"] == "gravada":
            exigir_inedita(atual, nomes_dos_membros(), confirmada, exceto=folha_id)
        return mudar_situacao(folha_id, ref, atual, {"situacao": atual["situacao_anterior"]})

    # --- Números ---

    @rotas.get("/numeros")
    def ver_numeros():
        """Noites e números de um ano. Sem ano, ou num ano sem folhas, mostra o mais recente."""
        nomes = nomes_dos_membros()
        gravadas = [_resumo(i, d, nomes) for i, d in ler_todos("resultados").items() if d["situacao"] == "gravada"]
        disponiveis = anos(gravadas)
        ano = request.args.get("ano")
        if ano not in disponiveis:
            ano = disponiveis[0] if disponiveis else None
        return jsonify({"anos": disponiveis, "ano": ano, **resumir([f for f in gravadas if f["data"][:4] == ano])})

    return rotas
