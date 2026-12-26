import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from conferencia import MESAS, conferir, rodada_da_mesa, validar

HOJE = "2027-02-01"


def linha(tipo, valor, dono=None, total=None, resolucao=None):
    """dono pode ser um número, None (sem dono) ou uma lista de (jogador, total) no empate."""
    if isinstance(dono, list):
        jogadas = [{"jogador": j, "total": t} for j, t in dono]
    else:
        jogadas = [] if dono is None else [{"jogador": dono, "total": total}]
    return {"tipo": tipo, "valor": valor, "jogadas": jogadas, "resolucao": resolucao}


def folha(linhas=(), jogadores=3, iniciais=None, **extra):
    iniciais = iniciais or [0] * jogadores
    return {
        "origem": "digitada", "modo": "jogadas",
        "data": "2027-01-25", "sede": "Sede Exemplo", "mesa": "Mesa 1",
        "jogadores": [{"membro_id": f"m{i}", "escrito": "", "inicial": v, "final": None, "caixa_escrita": None}
                      for i, v in enumerate(iniciais)],
        "linhas": list(linhas), **extra,
    }


# Um bloco de Bock e um de Ramsch completos, sem nenhum aviso.
CERTINHA = [
    linha("B", 72, 0, 72), linha("B", 48, 1, 48), linha("B", -96, 2, -96),
    linha("R", -40, 0, 32), linha("G", 96, 1, 144), linha("R", -55, 2, -151), linha("R", -30, 0, 2),
]


def ver(dados):
    return conferir(validar(dados), HOJE)


def codigos(avisos):
    return [a["codigo"] for a in avisos]


def pontos(resultado):
    return {p["jogador"]: p["pontos"] for p in resultado["placar"]}


class Contas(unittest.TestCase):
    def test_folha_certa_nao_tem_aviso_e_calcula_a_caixa(self):
        r = ver(folha(CERTINHA))
        self.assertEqual([[]] * 7, [l["avisos"] for l in r["linhas"]])
        self.assertEqual([], r["avisos"])
        self.assertEqual(0, r["pendencias"])
        self.assertEqual([
            {"jogador": 1, "pontos": 144, "colocacao": 1, "caixa": 0},
            {"jogador": 0, "pontos": 2, "colocacao": 2, "caixa": 710},
            {"jogador": 2, "pontos": -151, "colocacao": 3, "caixa": 1475},
        ], r["placar"])
        self.assertEqual(2185, r["caixa_total"])

    def test_erro_de_soma_avisa_so_na_linha_errada_e_sugere_o_certo(self):
        r = ver(folha([linha("B", 94, 0, 94), linha("BR", -152, 0, -56), linha("BR", -20, 0, -76)]))
        self.assertEqual([[], ["soma"], []], [codigos(l["avisos"]) for l in r["linhas"]])
        aviso = r["linhas"][1]["avisos"][0]
        self.assertTrue(aviso["bloqueia"])
        self.assertEqual(-58, aviso["sugestao"])
        self.assertIn("−58", aviso["texto"])
        self.assertEqual(1, r["pendencias"])
        self.assertEqual(-78, pontos(r)[0])

    def test_total_refeito_corrige_o_placar_final(self):
        r = ver(folha([linha("B", 94, 0, 94), linha("BR", -152, 0, -56, "refeito"), linha("BR", -20, 0, -76)]))
        self.assertEqual(0, r["pendencias"])
        self.assertEqual(-78, pontos(r)[0])
        self.assertEqual([94, -58, -78], [l["totais"][0] for l in r["linhas"]])
        self.assertEqual([], r["ressalvas"])

    def test_aceitar_assim_mesmo_mantem_o_total_do_papel_e_vira_ressalva(self):
        r = ver(folha([linha("B", 94, 0, 94), linha("BR", -152, 0, -56, "aceito"), linha("BR", -20, 0, -76)]))
        self.assertEqual(0, r["pendencias"])
        self.assertEqual(-76, pontos(r)[0])
        self.assertEqual(1, len(r["ressalvas"]))
        self.assertIn("Linha 2", r["ressalvas"][0])

    def test_total_vazio_e_calculado(self):
        r = ver(folha([linha("B", 72, 0), linha("B", 48, 0), linha("B", -96, 0, 24)]))
        self.assertEqual([[], [], []], [codigos(l["avisos"]) for l in r["linhas"]])
        self.assertEqual([72, 120, 24], [l["totais"][0] for l in r["linhas"]])

    def test_total_vazio_vindo_de_foto_avisa_sem_impedir(self):
        r = ver(folha([linha("B", 72, 0)], origem="foto"))
        self.assertEqual(["sem_total"], codigos(r["linhas"][0]["avisos"]))
        self.assertEqual(0, r["pendencias"])

    def test_valor_vazio_sugere_a_diferenca_entre_os_totais(self):
        r = ver(folha([linha("B", 72, 0, 72), linha("B", None, 0, 24)]))
        aviso = r["linhas"][1]["avisos"][0]
        self.assertEqual(("sem_valor", True, -48), (aviso["codigo"], aviso["bloqueia"], aviso["sugestao"]))
        aceita = ver(folha([linha("B", 72, 0, 72), linha("B", None, 0, 24, "aceito")]))
        self.assertEqual((0, 24), (aceita["pendencias"], pontos(aceita)[0]))

    def test_jogo_sem_dono_impede_e_se_aceito_nao_soma_para_ninguem(self):
        r = ver(folha([linha("B", 40)]))
        self.assertEqual(["sem_dono"], codigos(r["linhas"][0]["avisos"]))
        self.assertEqual(1, r["pendencias"])
        aceita = ver(folha([linha("B", 40, resolucao="aceito")]))
        self.assertEqual(0, aceita["pendencias"])
        self.assertEqual({0: 0, 1: 0, 2: 0}, pontos(aceita))
        self.assertEqual(1, len(aceita["ressalvas"]))

    def test_linha_totalmente_vazia_e_uma_pendencia_so(self):
        self.assertEqual(1, ver(folha([linha("B", None)]))["pendencias"])

    def test_empate_no_ramsch_pontua_os_dois(self):
        r = ver(folha([linha("R", -40, [(0, -40), (2, -40)])]))
        self.assertEqual({0: -40, 1: 0, 2: -40}, pontos(r))
        self.assertEqual([], r["linhas"][0]["avisos"])

    def test_empate_em_primeiro_nao_paga_e_o_proximo_e_terceiro(self):
        r = ver(folha([linha("B", 72, 0), linha("B", 72, 1), linha("B", -48, 2)]))
        self.assertEqual([(1, 0), (1, 0), (3, 600)], [(p["colocacao"], p["caixa"]) for p in r["placar"]])

    def test_continuacao_parte_dos_totais_trazidos(self):
        r = ver(folha([linha("B", 46, 2, -254)], iniciais=[-100, -1200, -300]))
        self.assertEqual({0: -100, 1: -1200, 2: -254}, pontos(r))
        self.assertTrue(r["inicio_nao_registrado"])
        self.assertFalse(ver(folha(CERTINHA))["inicio_nao_registrado"])


class Blocos(unittest.TestCase):
    def blocos(self, tipos, jogadores=3, iniciais=None):
        valor = {"B": 48, "R": -40, "G": 96}
        linhas = [linha(t, valor.get(t), n % jogadores) for n, t in enumerate(tipos)]
        r = ver(folha(linhas, jogadores, iniciais))
        return [i + 1 for i, l in enumerate(r["linhas"]) if "bloco" in codigos(l["avisos"])]

    def test_blocos_completos(self):
        self.assertEqual([], self.blocos("BBBGGRGRRBBB"))
        self.assertEqual([], self.blocos("BBBBGRRRRBBBB", jogadores=4))

    def test_linha_faltando_ou_sobrando_no_meio(self):
        self.assertEqual([4], self.blocos("BBBRRBBB"))
        self.assertEqual([1], self.blocos("BBRRRBBB"))
        self.assertEqual([4], self.blocos("BBBRRRRBBB"))

    def test_fim_incompleto_nao_avisa_mas_sobra_avisa(self):
        self.assertEqual([], self.blocos("BBBRR"))
        self.assertEqual([4], self.blocos("BBBRRRR"))

    def test_continuacao_pode_comecar_no_meio_do_bloco(self):
        self.assertEqual([], self.blocos("BRRRBBB", iniciais=[10, 0, 0]))
        self.assertEqual([1], self.blocos("BRRRBBB"))

    def test_sem_tipo_a_ordem_nao_e_conferida(self):
        r = ver(folha([linha("B", 48, 0), linha(None, 48, 0), linha("R", -40, 0), linha("B", 48, 0)]))
        self.assertEqual([[], ["sem_tipo"], [], []], [codigos(l["avisos"]) for l in r["linhas"]])

    def test_aviso_de_bloco_nao_impede_gravar(self):
        r = ver(folha([linha("B", 48, 0), linha("B", 48, 0), linha("R", -40, 0)]))
        self.assertEqual(0, r["pendencias"])


class ValorPossivel(unittest.TestCase):
    def improvavel(self, tipo, valor):
        avisos = ver(folha([linha(tipo, valor, 0)]))["linhas"][0]["avisos"]
        self.assertFalse([a for a in avisos if a["bloqueia"]])
        return codigos(avisos) == ["valor_improvavel"]

    def test_valores(self):
        for tipo, valor in [("B", 54), ("B", -96), ("G", -72), ("R", -41), ("R", 120), ("R", 240)]:
            self.assertFalse(self.improvavel(tipo, valor), (tipo, valor))
        for tipo, valor in [("B", 55), ("B", 0), ("G", 70), ("R", 67), ("R", 0)]:
            self.assertTrue(self.improvavel(tipo, valor), (tipo, valor))


class RamschNaRodadaDeBock(unittest.TestCase):
    """Quando ninguém assume o jogo na rodada de Bock, joga-se um Ramsch em dobro ("BR")."""

    def avisos(self, tipo, valor):
        return codigos(ver(folha([linha(tipo, valor, 0)]))["linhas"][0]["avisos"])

    def test_conta_como_jogada_do_bloco_de_bock(self):
        r = ver(folha([linha("B", 72, 0), linha("BR", -68, 1), linha("B", 48, 2),
                       linha("R", -40, 0), linha("R", -55, 1), linha("R", -30, 2)]))
        self.assertEqual([[]] * 6, [l["avisos"] for l in r["linhas"]])

    def test_empate_da_a_pontuacao_inteira_aos_dois(self):
        r = ver(folha([linha("BR", -120, [(0, -120), (1, None)])]))
        self.assertEqual({0: -120, 1: -120, 2: 0}, pontos(r))
        self.assertEqual(0, r["pendencias"])

    def test_bock_perdido_que_nenhum_jogo_declarado_da_vira_pergunta(self):
        for valor in (-68, -392, -74, -36):
            self.assertEqual(["ramsch_em_bock"], self.avisos("B", valor), valor)
        self.assertEqual(0, ver(folha([linha("B", -392, 0)]))["pendencias"])
        # naipe e Grand, com e sem Hand, e os Null
        for valor in (-54, -72, -80, -88, -96, -120, -160, -176, -192, -400, -92, -184, -70, -118, -368):
            self.assertEqual([], self.avisos("B", valor), valor)

    def test_valores_possiveis(self):
        for valor in (-68, -392, 240, 480):
            self.assertEqual([], self.avisos("BR", valor), valor)
        for valor in (-55, 0, 72, 120):  # tudo dobra: o Durchmarsch vale pelo menos 240
            self.assertEqual(["valor_improvavel"], self.avisos("BR", valor), valor)


class NovaRodadaDeRamsch(unittest.TestCase):
    """Quem perde 3 Ramsch no bloco pode pedir mais uma rodada de Ramsch."""

    def bloco(self, *donos):
        return [linha("R", -40, d) for d in donos] + [linha("B", 72, 0)]

    def avisa(self, linhas, **extra):
        return any("bloco" in codigos(l["avisos"]) for l in ver(folha(linhas, **extra))["linhas"])

    def test_bloco_dobrado_so_e_normal_se_alguem_perdeu_tres(self):
        self.assertFalse(self.avisa(self.bloco(1, 1, 1, 0, 2, 0)))
        self.assertFalse(self.avisa(self.bloco(1, 1, 0, 1, 2, 0, 1, 2), jogadores=4))
        self.assertTrue(self.avisa(self.bloco(1, 1, 2, 0, 2, 0)))

    def test_nova_rodada_incompleta_no_meio_ainda_avisa(self):
        self.assertTrue(self.avisa(self.bloco(1, 1, 1, 0)))

    def test_empate_conta_como_derrota_dos_dois(self):
        empate = [(0, None), (1, None)]
        linhas = [linha("R", -40, empate)] * 3 + self.bloco(2, 2, 0)
        self.assertFalse(self.avisa(linhas))


class Cabecalho(unittest.TestCase):
    def gerais(self, **extra):
        dados = folha(CERTINHA)
        dados.update(extra)
        return ver(dados)

    def test_campos_que_faltam_impedem_gravar(self):
        for campo in ("data", "sede", "mesa"):
            r = self.gerais(**{campo: ""})
            self.assertEqual([f"sem_{campo}"], codigos(r["avisos"]))
            self.assertEqual(1, r["pendencias"])

    def test_jogador_sem_membro_ou_repetido(self):
        dados = folha(CERTINHA)
        dados["jogadores"][1]["membro_id"] = None
        self.assertEqual(["sem_membro"], codigos(ver(dados)["avisos"]))
        dados["jogadores"][1]["membro_id"] = "m0"
        r = ver(dados)
        self.assertEqual(["membro_repetido"], codigos(r["avisos"]))
        self.assertEqual(1, r["pendencias"])

    def test_sem_nenhuma_jogada(self):
        self.assertEqual(["sem_jogadas"], codigos(ver(folha([]))["avisos"]))

    def test_data_no_futuro_so_informa(self):
        r = self.gerais(data="2072-01-25")
        self.assertEqual((["data_futura"], 0), (codigos(r["avisos"]), r["pendencias"]))

    def test_caixa_escrita_diferente_so_informa(self):
        dados = folha(CERTINHA)
        dados["jogadores"][0]["caixa_escrita"] = 710
        self.assertEqual([], ver(dados)["avisos"])
        dados["jogadores"][0]["caixa_escrita"] = 700
        r = ver(dados)
        self.assertEqual((["caixa"], 0), (codigos(r["avisos"]), r["pendencias"]))
        self.assertIn("R$ 7,10", r["avisos"][0]["texto"])

    def test_rodada_sai_da_mesa(self):
        self.assertEqual([1, 1, 1, 1, 2, 2, 2, 2], [rodada_da_mesa(m) for m in MESAS])


class SoPlacar(unittest.TestCase):
    def test_usa_os_pontos_finais(self):
        dados = folha(modo="placar")
        for j, v in zip(dados["jogadores"], (40, -12, None)):
            j["final"] = v
        r = ver(dados)
        self.assertEqual((["sem_placar"], 1), (codigos(r["avisos"]), r["pendencias"]))
        dados["jogadores"][2]["final"] = -58
        r = ver(dados)
        self.assertEqual(([], 0, 750), (r["avisos"], r["pendencias"], r["caixa_total"]))
        self.assertEqual({0: 40, 1: -12, 2: -58}, pontos(r))
        self.assertFalse(r["inicio_nao_registrado"])


class Conformidade(unittest.TestCase):
    def conforme(self, problemas, total):
        linhas = [linha("B", 2, 0)] * (total - problemas) + [linha("B", 2)] * problemas
        return ver(folha(linhas))["conforme"]

    def test_tres_problemas_e_mais_de_dez_por_cento(self):
        self.assertTrue(self.conforme(2, 10))
        self.assertTrue(self.conforme(3, 39))
        self.assertFalse(self.conforme(4, 39))
        self.assertFalse(self.conforme(3, 20))

    def test_total_vazio_conta_como_problema_so_na_foto(self):
        linhas = [linha("B", 2, 0)] * 10
        self.assertFalse(ver(folha(linhas, origem="foto"))["conforme"])
        self.assertTrue(ver(folha(linhas))["conforme"])


class Validacao(unittest.TestCase):
    def recusa(self, muda):
        dados = copy.deepcopy(folha(CERTINHA))
        muda(dados)
        with self.assertRaises(ValueError) as erro:
            validar(dados)
        self.assertTrue(str(erro.exception).endswith("."), erro.exception)

    def test_recusa_formato_invalido(self):
        for muda in (
            lambda d: d.update(jogadores=d["jogadores"][:2]),
            lambda d: d.update(jogadores=d["jogadores"] * 2),
            lambda d: d.update(jogadores="Ana"),
            lambda d: d.update(modo="outro"),
            lambda d: d.update(origem="outra"),
            lambda d: d.update(mesa="Mesa 99"),
            lambda d: d.update(data="25/01/2027"),
            lambda d: d.update(data="2027-02-30"),
            lambda d: d.update(sede="x" * 81),
            lambda d: d.update(linhas=[linha("B", 2, 0)] * 301),
            lambda d: d["linhas"][0].update(tipo="X"),
            lambda d: d["linhas"][0].update(valor="72"),
            lambda d: d["linhas"][0].update(valor=True),
            lambda d: d["linhas"][0].update(valor=1_000_000),
            lambda d: d["linhas"][0].update(resolucao="talvez"),
            lambda d: d["linhas"][0].update(jogadas=[{"jogador": 3, "total": 1}]),
            lambda d: d["linhas"][0].update(jogadas=[{"jogador": 0, "total": 1}] * 2),
            lambda d: d["linhas"].append("nada"),
        ):
            self.recusa(muda)
        for dados in (None, [], "folha"):
            with self.assertRaises(ValueError):
                validar(dados)

    def test_limpa_espacos_e_descarta_campos_estranhos(self):
        limpa = validar({**folha(CERTINHA), "sede": "  Sede   Exemplo ", "intruso": 1})
        self.assertEqual("Sede Exemplo", limpa["sede"])
        self.assertNotIn("intruso", limpa)

    def test_nao_altera_o_que_recebeu(self):
        dados = folha(CERTINHA)
        antes = copy.deepcopy(dados)
        conferir(validar(dados), HOJE)
        self.assertEqual(antes, dados)


if __name__ == "__main__":
    unittest.main()
