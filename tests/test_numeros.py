import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from numeros import anos, resumir


def mesa(data, nome_da_mesa, sede="Sede Exemplo", **pontos):
    """Uma folha gravada como a lista de folhas a devolve. O nome do jogador serve também de id."""
    ordem = sorted(pontos.items(), key=lambda p: -p[1])
    return {"id": f"{data} {nome_da_mesa}", "data": data, "sede": sede, "mesa": nome_da_mesa, "placar": [
        {"membro_id": nome.lower(), "nome": nome, "pontos": valor,
         "colocacao": 1 + sum(v > valor for v in pontos.values()), "caixa": 0} for nome, valor in ordem]}


def jogador(resultado, nome):
    return next(j for j in resultado["jogadores"] if j["nome"] == nome)


class NumerosDosJogadores(unittest.TestCase):
    def test_conta_noites_mesas_vitorias_e_media(self):
        r = resumir([
            mesa("2027-01-08", "Mesa 1", Ana=100, Bruno=20, Celia=-50),
            mesa("2027-01-08", "Mesa Campeã", Ana=-31, Bruno=60, Davi=0),
            mesa("2027-01-15", "Mesa 1", Ana=10, Celia=80, Davi=5),
        ])
        self.assertEqual({"membro_id": "ana", "nome": "Ana", "noites": 2, "mesas": 3, "vitorias": 1, "media": 26.3},
                         jogador(r, "Ana"))
        self.assertEqual({"membro_id": "davi", "nome": "Davi", "noites": 2, "mesas": 2, "vitorias": 0, "media": 2.5},
                         jogador(r, "Davi"))

    def test_empate_no_primeiro_lugar_vale_vitoria_para_os_dois(self):
        r = resumir([mesa("2027-01-08", "Mesa 1", Ana=50, Bruno=50, Celia=0)])
        self.assertEqual([1, 1, 0], [j["vitorias"] for j in r["jogadores"]])

    def test_jogadores_em_ordem_alfabetica_sem_ligar_para_acento(self):
        r = resumir([mesa("2027-01-08", "Mesa 1", Zeca=1, Édson=2, ana=3, Fábio=4)])
        self.assertEqual(["ana", "Édson", "Fábio", "Zeca"], [j["nome"] for j in r["jogadores"]])


class Noites(unittest.TestCase):
    def test_mais_recente_primeiro_e_mesas_na_ordem_em_que_sao_jogadas(self):
        r = resumir([
            mesa("2027-01-08", "Mesa Campeã", Ana=1, Bruno=0, Celia=0),
            mesa("2027-01-08", "Mesa Segundos", Davi=1, Elisa=0, Fabio=0),
            mesa("2027-01-08", "Mesa 2", Davi=1, Elisa=0, Fabio=0),
            mesa("2027-01-08", "Mesa 1", Ana=1, Bruno=0, Celia=0),
            mesa("2027-01-15", "Mesa 1", Ana=1, Bruno=0, Celia=0),
        ])
        self.assertEqual(["2027-01-15", "2027-01-08"], [n["data"] for n in r["noites"]])
        self.assertEqual(["Mesa 1", "Mesa 2", "Mesa Campeã", "Mesa Segundos"],
                         [m["mesa"] for m in r["noites"][1]["mesas"]])
        self.assertEqual("Ana", r["noites"][0]["mesas"][0]["placar"][0]["nome"])

    def test_sede_escrita_de_dois_jeitos_aparece_uma_vez(self):
        r = resumir([
            mesa("2027-01-08", "Mesa 1", sede="Sede Exemplo", Ana=1, Bruno=0, Celia=0),
            mesa("2027-01-08", "Mesa 2", sede="sede exemplo", Davi=1, Elisa=0, Fabio=0),
        ])
        self.assertEqual(["Sede Exemplo"], r["noites"][0]["sedes"])

    def test_sem_folhas(self):
        self.assertEqual({"jogadores": [], "noites": []}, resumir([]))
        self.assertEqual([], anos([]))

    def test_anos_do_mais_novo_para_o_mais_antigo(self):
        self.assertEqual(["2028", "2027"], anos([{"data": "2027-01-08"}, {"data": "2028-02-01"}, {"data": "2027-03-01"}]))


if __name__ == "__main__":
    unittest.main()
