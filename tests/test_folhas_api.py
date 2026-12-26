import io
import unittest
from contextlib import redirect_stdout

from support import FakeDb, load_app
from test_conferencia import CERTINHA, folha, linha

app_module = load_app()


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.db = app_module.db = FakeDb()
        self.client = app_module.app.test_client()

    def pedir(self, method, url, body=None, espera=200):
        with redirect_stdout(io.StringIO()):
            resposta = self.client.open(url, method=method, json=body)
        self.assertEqual(espera, resposta.status_code, resposta.get_data(as_text=True)[:300])
        return resposta.get_json()

    def novo_membro(self, nome, apelidos=(), situacao="ativo"):
        return self.pedir("POST", "/api/membros",
                          {"nome": nome, "apelidos": list(apelidos), "situacao": situacao}, 201)

    def banco(self, colecao):
        return {d.id: d.to_dict() for d in self.db.collection(colecao).stream()}


class Membros(ApiTestCase):
    def test_lista_em_ordem_alfabetica_sem_ligar_para_acento(self):
        for nome in ("Zeca", "Édson", "ana", "Fábio"):
            self.novo_membro(nome)
        self.assertEqual(["ana", "Édson", "Fábio", "Zeca"], [m["nome"] for m in self.pedir("GET", "/api/membros")])

    def test_edita_nome_apelidos_e_situacao(self):
        m = self.novo_membro("Bruno", ["Bru"])
        novo = {"nome": "Bruno C.", "apelidos": ["Bru", "B"], "situacao": "inativo"}
        self.assertEqual({"id": m["id"], **novo}, self.pedir("PUT", f"/api/membros/{m['id']}", novo))
        self.assertEqual([{"id": m["id"], **novo}], self.pedir("GET", "/api/membros"))
        self.pedir("PUT", "/api/membros/nao-existe", novo, 404)

    def test_recusa_nome_vazio_e_situacao_desconhecida(self):
        self.pedir("POST", "/api/membros", {"nome": "  "}, 400)
        self.pedir("POST", "/api/membros", {"nome": "Ana", "situacao": "chefe"}, 400)
        self.pedir("POST", "/api/membros", {"nome": "Ana", "apelidos": "A"}, 400)
        self.pedir("POST", "/api/membros", None, 400)
        self.assertEqual([], self.pedir("GET", "/api/membros"))

    def test_nome_repetido_e_recusado_mesmo_mudando_acento_ou_maiuscula(self):
        ana = self.novo_membro("Célia")
        self.pedir("POST", "/api/membros", {"nome": " CELIA "}, 409)
        self.pedir("PUT", f"/api/membros/{ana['id']}", {"nome": "celia"})  # ela mesma pode
        outro = self.novo_membro("Davi")
        self.pedir("PUT", f"/api/membros/{outro['id']}", {"nome": "Celia"}, 409)

    def test_apelidos_podem_repetir_entre_membros_e_sao_limpos(self):
        self.assertEqual(["A", "Aninha"], self.novo_membro("Ana", [" A ", "", "a", "Aninha"])["apelidos"])
        self.assertEqual(["A"], self.novo_membro("Alice", ["A"])["apelidos"])

    def test_situacao_padrao_e_ativo(self):
        self.assertEqual("ativo", self.pedir("POST", "/api/membros", {"nome": "Ana"}, 201)["situacao"])

    def test_sem_banco_responde_que_esta_fora_do_ar(self):
        app_module.db = None
        self.assertIn("error", self.pedir("GET", "/api/membros", espera=503))

    def test_rotas_novas_nao_aceitam_outros_sites_e_as_antigas_continuam_iguais(self):
        def liberado(url, method="GET"):
            with redirect_stdout(io.StringIO()):
                r = self.client.open(url, method=method, headers={"Origin": "https://outro.example"})
            return "Access-Control-Allow-Origin" in r.headers
        for url in ("/api/membros", "/api/folhas", "/api/numeros"):
            self.assertFalse(liberado(url), url)
        for url in ("/api/game/x", "/api/game/x/calculate", "/api/start_game"):
            self.assertTrue(liberado(url, "OPTIONS"), url)


class Folhas(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.ids = [self.novo_membro(n)["id"] for n in ("Ana", "Bruno", "Célia", "Davi")]

    def folha(self, linhas=CERTINHA, membros=(0, 1, 2), **extra):
        dados = folha(linhas, **extra)
        for jogador, m in zip(dados["jogadores"], membros):
            jogador["membro_id"] = self.ids[m]
        return dados

    def gravar(self, dados=None, situacao="gravada", espera=201, **extra):
        return self.pedir("POST", "/api/folhas", {"folha": dados or self.folha(), "situacao": situacao, **extra}, espera)

    def corrigir(self, salvo, dados, situacao="gravada", espera=200, **extra):
        corpo = {"folha": dados, "situacao": situacao, "revisao": salvo["revisao"], **extra}
        return self.pedir("PUT", f"/api/folhas/{salvo['id']}", corpo, espera)

    def test_conferir_nao_grava_nada(self):
        r = self.pedir("POST", "/api/folhas/conferir", {"folha": self.folha()})
        self.assertEqual((0, 2185), (r["pendencias"], r["caixa_total"]))
        self.assertEqual({}, self.banco("resultados"))
        self.pedir("POST", "/api/folhas/conferir", {"folha": {"jogadores": []}}, 400)
        self.pedir("POST", "/api/folhas/conferir", None, 400)

    def test_grava_o_que_o_ranking_vai_precisar(self):
        salvo = self.gravar(self.folha(mesa="Mesa Campeã"))
        guardado = self.banco("resultados")[salvo["id"]]
        self.assertEqual([
            {"membro_id": self.ids[1], "nome": "Bruno", "pontos": 144, "colocacao": 1, "caixa": 0},
            {"membro_id": self.ids[0], "nome": "Ana", "pontos": 2, "colocacao": 2, "caixa": 710},
            {"membro_id": self.ids[2], "nome": "Célia", "pontos": -151, "colocacao": 3, "caixa": 1475},
        ], guardado["placar"])
        self.assertEqual(("gravada", 2, [], False, True, 1),
                         tuple(guardado[c] for c in ("situacao", "rodada", "ressalvas", "inicio_nao_registrado",
                                                     "tem_jogadas", "revisao")))
        self.assertEqual(7, len(guardado["folha"]["linhas"]))
        self.assertEqual(guardado["folha"], self.pedir("GET", f"/api/folhas/{salvo['id']}")["folha"])

    def test_com_pendencia_nao_grava_mas_guarda_para_depois(self):
        dados = self.folha([linha("B", 40)])
        r = self.gravar(dados, espera=422)
        self.assertEqual(1, r["conferencia"]["pendencias"])
        self.assertEqual({}, self.banco("resultados"))
        salvo = self.gravar(dados, "pendente")
        self.assertEqual("pendente", self.banco("resultados")[salvo["id"]]["situacao"])

    def test_pendente_aceita_folha_quase_vazia(self):
        self.gravar(folha([], data="", sede="", mesa="") | {"jogadores": [{}, {}, {}]}, "pendente")

    def test_situacao_ou_membro_desconhecido(self):
        self.gravar(situacao="excluida", espera=400)
        dados = self.folha()
        dados["jogadores"][0]["membro_id"] = "nao-existe"
        self.gravar(dados, espera=400)
        self.gravar(dados, "pendente", espera=400)

    def test_mesma_data_sede_e_mesa_pede_confirmacao(self):
        primeira = self.gravar()
        repetida = self.folha([linha("B", 72, 3 - 1)], membros=(0, 1, 3), sede=" sede  EXEMPLO ")
        r = self.gravar(repetida, espera=409)
        self.assertEqual([primeira["id"]], [d["id"] for d in r["repetidas"]])
        self.assertEqual(1, len(self.banco("resultados")))
        self.gravar(repetida, confirmar_repetida=True)
        self.assertEqual(2, len(self.banco("resultados")))

    def test_mesmos_jogadores_e_placar_pede_confirmacao(self):
        self.gravar()
        self.gravar(self.folha(data="2027-01-26", mesa="Mesa 2"), espera=409)

    def test_mesas_diferentes_da_mesma_noite_nao_sao_repetidas(self):
        self.gravar()
        self.gravar(self.folha([linha("B", 72, 0)], mesa="Mesa 2"))

    def test_pendente_e_excluida_nao_contam_como_repetidas(self):
        self.gravar(situacao="pendente")
        gravada = self.gravar()
        self.pedir("POST", f"/api/folhas/{gravada['id']}/excluir")
        self.gravar()

    def test_corrigir_nao_acusa_ela_mesma_e_guarda_a_versao_anterior(self):
        salvo = self.gravar()
        nova = self.corrigir(salvo, self.folha([linha("B", 72, 0)]))
        self.assertEqual(2, nova["revisao"])
        guardado = self.banco("resultados")[salvo["id"]]
        self.assertEqual(72, guardado["placar"][0]["pontos"])
        self.assertEqual([7], [len(v["folha"]["linhas"]) for v in guardado["versoes"]])

    def test_guarda_no_maximo_vinte_versoes(self):
        salvo = self.gravar()
        for n in range(23):
            salvo = self.corrigir(salvo, self.folha([linha("B", 2 + 2 * n, 0)]))
        versoes = self.banco("resultados")[salvo["id"]]["versoes"]
        self.assertEqual(20, len(versoes))
        self.assertEqual(2 + 2 * 21, versoes[-1]["folha"]["linhas"][0]["valor"])

    def test_editar_pendente_nao_acumula_versoes(self):
        salvo = self.gravar(situacao="pendente")
        self.corrigir(salvo, self.folha())
        self.assertEqual([], self.banco("resultados")[salvo["id"]]["versoes"])

    def test_gravada_nao_volta_a_ter_pendencia(self):
        salvo = self.gravar()
        self.corrigir(salvo, self.folha([linha("B", 40)]), espera=422)
        self.assertEqual(1, self.banco("resultados")[salvo["id"]]["revisao"])

    def test_edicao_antiga_nao_apaga_a_mais_nova(self):
        salvo = self.gravar()
        self.corrigir(salvo, self.folha([linha("B", 72, 0)]))
        r = self.corrigir(salvo, self.folha([linha("B", 48, 1)]), espera=409)
        self.assertNotIn("repetidas", r)
        self.assertEqual(72, self.banco("resultados")[salvo["id"]]["placar"][0]["pontos"])

    def test_excluir_e_restaurar_devolve_a_situacao_anterior(self):
        for situacao in ("pendente", "gravada"):
            salvo = self.gravar(situacao=situacao)
            url = f"/api/folhas/{salvo['id']}"
            self.assertEqual("excluida", self.pedir("POST", url + "/excluir")["situacao"])
            self.pedir("POST", url + "/excluir")  # repetir não perde a situação anterior
            self.assertEqual(situacao, self.pedir("POST", url + "/restaurar")["situacao"])
            self.assertEqual(situacao, self.pedir("POST", url + "/restaurar")["situacao"])

    def test_excluida_nao_pode_ser_editada(self):
        salvo = self.gravar()
        excluida = self.pedir("POST", f"/api/folhas/{salvo['id']}/excluir")
        self.corrigir(excluida, self.folha(), espera=409)

    def test_restaurar_uma_que_virou_repetida_pede_confirmacao(self):
        antiga = self.gravar()
        self.pedir("POST", f"/api/folhas/{antiga['id']}/excluir")
        self.gravar()
        url = f"/api/folhas/{antiga['id']}/restaurar"
        self.pedir("POST", url, {}, 409)
        self.pedir("POST", url, {"confirmar_repetida": True})

    def test_lista_resumida_da_mais_recente_para_a_mais_antiga(self):
        for dia in ("05", "20", "11"):
            self.gravar(self.folha([linha("B", 2 * int(dia), 0)], data=f"2027-01-{dia}"))
        lista = self.pedir("GET", "/api/folhas")
        self.assertEqual(["2027-01-20", "2027-01-11", "2027-01-05"], [f["data"] for f in lista])
        self.assertNotIn("folha", lista[0])
        self.assertNotIn("versoes", lista[0])
        self.assertEqual(("Sede Exemplo", "Mesa 1", "gravada"), (lista[0]["sede"], lista[0]["mesa"], lista[0]["situacao"]))
        self.assertEqual("Ana", lista[0]["placar"][0]["nome"])

    def test_nome_na_lista_acompanha_o_cadastro(self):
        self.gravar()
        self.pedir("PUT", f"/api/membros/{self.ids[1]}", {"nome": "Bruno C."})
        self.assertEqual("Bruno C.", self.pedir("GET", "/api/folhas")[0]["placar"][0]["nome"])

    def test_folha_que_nao_existe(self):
        self.pedir("GET", "/api/folhas/nada", espera=404)
        self.pedir("PUT", "/api/folhas/nada", {"folha": self.folha(), "situacao": "gravada", "revisao": 1}, 404)
        self.pedir("POST", "/api/folhas/nada/excluir", espera=404)
        self.pedir("POST", "/api/folhas/nada/restaurar", espera=404)

    def da_partida(self, partida_id="p1", pontos=(40, 10, -20), **extra):
        """A folha que a tela monta com o placar final de uma partida ao vivo."""
        dados = self.folha([], modo="placar", origem="partida", partida_id=partida_id, **extra)
        for jogador, valor in zip(dados["jogadores"], pontos):
            jogador["final"] = valor
        return dados

    def test_folha_da_partida_ao_vivo_guarda_de_qual_partida_veio(self):
        salvo = self.gravar(self.da_partida())
        self.assertEqual("p1", salvo["partida_id"])
        self.assertEqual(["p1"], [f["partida_id"] for f in self.pedir("GET", "/api/folhas")])
        aberta = self.pedir("GET", f"/api/folhas/{salvo['id']}")["folha"]
        self.assertEqual(("partida", "p1"), (aberta["origem"], aberta["partida_id"]))

    def test_folha_de_papel_nao_tem_partida(self):
        self.assertIsNone(self.gravar()["partida_id"])

    def test_mesma_partida_ao_vivo_pede_confirmacao_mesmo_com_outros_dados(self):
        self.gravar(self.da_partida())
        outra = self.da_partida(pontos=(1, 2, 3), data="2027-01-26", mesa="Mesa 2")
        r = self.gravar(outra, espera=409)
        self.assertEqual(["p1"], [f["partida_id"] for f in r["repetidas"]])
        self.gravar({**outra, "partida_id": "p2"})

    def test_folhas_de_papel_nao_sao_repetidas_por_nao_terem_partida(self):
        self.gravar()
        self.gravar(self.folha([linha("B", 72, 0)], data="2027-01-26"))

    def test_corrigir_a_folha_da_partida_mantem_a_ligacao(self):
        salvo = self.gravar(self.da_partida())
        nova = self.corrigir(salvo, self.da_partida(pontos=(90, 10, -20)))
        self.assertEqual(("p1", 90), (nova["partida_id"], nova["placar"][0]["pontos"]))

    def test_numeros_contam_so_as_folhas_gravadas_do_ano(self):
        self.gravar(self.da_partida("p1"))
        self.gravar(self.da_partida("p2", (5, 60, 0), data="2028-01-10"))
        self.gravar(self.da_partida("p3", (70, 0, 1), data="2027-02-01"), "pendente")
        excluida = self.gravar(self.da_partida("p4", (80, 0, 1), data="2027-03-01"))
        self.pedir("POST", f"/api/folhas/{excluida['id']}/excluir")

        r = self.pedir("GET", "/api/numeros?ano=2027")
        self.assertEqual((["2028", "2027"], "2027"), (r["anos"], r["ano"]))
        self.assertEqual(["2027-01-25"], [n["data"] for n in r["noites"]])
        self.assertEqual([("Ana", 1, 1), ("Bruno", 1, 0), ("Célia", 1, 0)],
                         [(j["nome"], j["mesas"], j["vitorias"]) for j in r["jogadores"]])

    def test_numeros_abrem_no_ano_mais_recente(self):
        self.gravar(self.da_partida("p1"))
        self.gravar(self.da_partida("p2", (5, 60, 0), data="2028-01-10"))
        for url in ("/api/numeros", "/api/numeros?ano=1999", "/api/numeros?ano=abc"):
            self.assertEqual("2028", self.pedir("GET", url)["ano"], url)

    def test_numeros_sem_nenhuma_folha(self):
        self.assertEqual({"anos": [], "ano": None, "jogadores": [], "noites": []}, self.pedir("GET", "/api/numeros"))

    def test_numeros_usam_o_nome_atual_do_cadastro(self):
        self.gravar(self.da_partida())
        self.pedir("PUT", f"/api/membros/{self.ids[1]}", {"nome": "Bruno C."})
        self.assertEqual(["Ana", "Bruno C.", "Célia"], [j["nome"] for j in self.pedir("GET", "/api/numeros")["jogadores"]])

    def test_partidas_ao_vivo_ficam_intactas(self):
        self.db.collection("partidas").document("p1").set({"scores": {"Ana": 1}})
        salvo = self.gravar()
        self.pedir("POST", f"/api/folhas/{salvo['id']}/excluir")
        self.assertEqual({"p1": {"scores": {"Ana": 1}}}, self.banco("partidas"))


if __name__ == "__main__":
    unittest.main()
