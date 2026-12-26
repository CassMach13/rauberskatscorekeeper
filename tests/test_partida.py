import io
import unittest
from contextlib import redirect_stdout

from support import FakeDb, firestore_size, load_app, play

app_module = load_app()

DETALHES = {
    "date": "10/01/2027", "venue": "Sede Exemplo", "table": "Mesa 2",
    "start_time": "15:00", "end_time": "00:00",
}
JOGADORES = ["Ana", "Bruno C.", "Célia"]


class PartidaTestCase(unittest.TestCase):
    def setUp(self):
        self.db = app_module.db = FakeDb()
        self.client = app_module.app.test_client()
        self.game_id = self.request(
            "POST", "/api/start_game", {"player_names": JOGADORES, **DETALHES}
        )["game_id"]

    def request(self, method, url, body=None):
        with redirect_stdout(io.StringIO()):
            response = self.client.open(url, method=method, json=body)
        self.assertLess(response.status_code, 300, response.get_json())
        return response.get_json()

    def game(self, action="", body=None):
        url = f"/api/game/{self.game_id}"
        if not action:
            return self.request("GET", url)
        return self.request("POST", f"{url}/{action}", body or {})

    def recusa(self, url, body):
        """Envia algo que o servidor deve recusar e devolve o código e a mensagem."""
        with redirect_stdout(io.StringIO()):
            response = self.client.post(url, json=body)
        return response.status_code, (response.get_json() or {}).get("error", "")

    def stored(self):
        return self.db.collection("partidas").document(self.game_id)

    def play_hands(self, count):
        """Joga alternando os jogadores e respeitando as rodadas de Bock e Ramsch."""
        state = self.game()
        for n in range(count):
            jogador = JOGADORES[n % 3]
            if state["current_mode"] == "Ramsch":
                state = self.game("calculate", play(jogador, "ramsch", pontos_ramsch="40", com_sem=""))
            else:
                state = self.game("calculate", play(jogador, kontra=n % 2 == 0, perdeu=n % 5 == 0))
        return state


class DetalhesDaPartida(PartidaTestCase):
    def assertDetalhes(self, state):
        self.assertEqual(DETALHES, {k: state.get(k) for k in DETALHES})

    def test_continuam_salvos_depois_de_uma_jogada(self):
        self.game("calculate", play("Ana"))
        self.assertDetalhes(self.game())

    def test_continuam_salvos_depois_de_desfazer(self):
        self.game("calculate", play("Ana"))
        self.game("undo")
        self.assertDetalhes(self.game())


class PartidaLonga(PartidaTestCase):
    def test_aceita_150_jogadas_com_folga(self):
        state = self.play_hands(150)
        self.assertEqual(150, len(state["game_history"]))
        self.assertLess(firestore_size(self.stored().get().to_dict()), 300_000)


class Desfazer(PartidaTestCase):
    CAMPOS = ("scores", "current_mode", "dealer_index", "game_history", "bock_rounds_played",
              "ramsch_rounds_played", "ramsch_scores_count", "awaiting_ramsch_decision", "ramsch_candidates")

    def view(self, state):
        return {campo: state[campo] for campo in self.CAMPOS}

    def test_volta_jogada_por_jogada_ate_o_inicio(self):
        jogadas = [
            play("Ana"), play("Célia", "grand hand"), play("Bruno C.", "null", perdeu=True), play("Ana"),
            play("Ana", "ramsch", pontos_ramsch="50"),
            play("Ana", "ramsch", pontos_ramsch="45", houve_empate=True, empates="Célia"),
            play("Ana", "ramsch", pontos_ramsch="61"),
        ]
        antes = []
        for jogada in jogadas:
            antes.append(self.view(self.game()))
            self.game("calculate", jogada)
        self.assertTrue(self.game()["awaiting_ramsch_decision"])

        for esperado in reversed(antes):
            self.assertEqual(esperado, self.view(self.game("undo")))

    def test_funciona_em_partida_salva_no_formato_antigo(self):
        antes = self.view(self.play_hands(8))
        self.play_hands(1)
        doc = self.stored().get().to_dict()
        for n, estado in enumerate(doc["previous_states"]):
            estado.pop("history_length", None)
            estado["game_history"] = doc["game_history"][:n]
        self.stored().set(doc)

        self.play_hands(1)
        salvo = self.stored().get().to_dict()
        self.assertFalse([e for e in salvo["previous_states"] if "game_history" in e])

        self.game("undo")
        self.assertEqual(antes, self.view(self.game("undo")))


class FimDeJogo(PartidaTestCase):
    def test_partida_nova_ainda_nao_terminou(self):
        self.assertIs(False, self.game().get("finished"))

    def test_finalizar_fica_registrado_com_horario(self):
        self.game("calculate", play("Ana"))
        self.game("finish")
        state = self.game()
        self.assertTrue(state["finished"])
        self.assertTrue(state["finished_at"])

    def test_nova_jogada_reabre_a_partida(self):
        self.game("calculate", play("Ana"))
        self.game("finish")
        state = self.game("calculate", play("Célia"))
        self.assertFalse(state["finished"])
        self.assertIsNone(state["finished_at"])

    def test_desfazer_reabre_a_partida(self):
        self.game("calculate", play("Ana"))
        self.game("finish")
        self.assertFalse(self.game("undo")["finished"])

    def test_finalizar_partida_inexistente_responde_404(self):
        with redirect_stdout(io.StringIO()):
            response = self.client.post("/api/game/naoexiste/finish")
        self.assertEqual(404, response.status_code)
        self.assertEqual("Partida não encontrada.", (response.get_json() or {}).get("error"))


class EnvioRepetido(PartidaTestCase):
    """Com sinal ruim a resposta se perde e a pessoa toca de novo: nada pode valer em dobro."""

    def test_mesma_jogada_enviada_de_novo_vale_uma_vez(self):
        primeira = self.game("calculate", play("Ana", jogada_id="a1"))
        repetida = self.game("calculate", play("Ana", jogada_id="a1"))
        self.assertEqual(1, len(repetida["game_history"]))
        for campo in ("scores", "dealer_index", "current_mode", "bock_rounds_played"):
            self.assertEqual(primeira[campo], repetida[campo], campo)

    def test_jogadas_iguais_com_identificacao_diferente_valem_as_duas(self):
        self.game("calculate", play("Ana", jogada_id="a1"))
        self.assertEqual(2, len(self.game("calculate", play("Ana", jogada_id="a2"))["game_history"]))

    def test_tela_antiga_sem_identificacao_continua_funcionando(self):
        self.game("calculate", play("Ana"))
        self.assertEqual(2, len(self.game("calculate", play("Ana"))["game_history"]))

    def test_desfazer_enviado_de_novo_desfaz_so_uma_jogada(self):
        self.play_hands(3)
        self.assertEqual(2, len(self.game("undo", {"jogadas": 3})["game_history"]))
        self.assertEqual(2, len(self.game("undo", {"jogadas": 3})["game_history"]))

    def test_finalizar_de_novo_mantem_o_horario(self):
        self.game("calculate", play("Ana"))
        primeiro = self.game("finish")["finished_at"]
        guardado = self.stored().get().to_dict()["finished_at"]
        self.game("finish")
        self.assertTrue(primeiro)
        self.assertEqual(guardado, self.stored().get().to_dict()["finished_at"])


class IniciarPartida(PartidaTestCase):
    ID = "0f8fad5b-d9cb-469f-a165-70867728950e"

    def iniciar(self, **extra):
        return self.request("POST", "/api/start_game", {"player_names": JOGADORES, **DETALHES, **extra})

    def quantas(self):
        return len(list(self.db.collection("partidas").stream()))

    def test_mesmo_pedido_de_novo_nao_cria_outra_partida(self):
        antes = self.quantas()
        self.game_id = self.iniciar(partida_id=self.ID)["game_id"]
        self.game("calculate", play("Ana"))
        self.assertEqual(self.game_id, self.iniciar(partida_id=self.ID)["game_id"])
        self.assertEqual(antes + 1, self.quantas())
        self.assertEqual(1, len(self.game()["game_history"]))

    def test_identificacao_estranha_e_recusada(self):
        for ruim in ("a/b", "curto", 5, "x" * 65):
            self.assertEqual(400, self.recusa("/api/start_game", {"player_names": JOGADORES, "partida_id": ruim})[0], ruim)

    def test_nomes_repetidos_sao_recusados(self):
        for nomes in (["Ana", "Ana", "Célia"], ["Ana", " ana ", "Célia"]):
            status, erro = self.recusa("/api/start_game", {"player_names": nomes})
            self.assertEqual(400, status)
            self.assertIn("nome diferente", erro)

    def test_nome_vazio_ou_lista_estranha_e_recusado(self):
        for nomes in (["Ana", "  ", "Célia"], ["Ana", None, "Célia"], ["Ana", "Bruno"], "Ana", None):
            self.assertEqual(400, self.recusa("/api/start_game", {"player_names": nomes})[0], nomes)

    def test_guarda_quem_e_cada_jogador_no_cadastro_ate_o_fim(self):
        ids = ["m1", None, "m3"]
        self.game_id = self.iniciar(membro_ids=ids)["game_id"]
        self.game("calculate", play("Ana"))
        self.game("undo")
        self.assertEqual(ids, self.game("finish")["membro_ids"])

    def test_sem_cadastro_a_partida_comeca_do_mesmo_jeito(self):
        self.assertEqual([None, None, None], self.game()["membro_ids"])

    def test_lista_estranha_do_cadastro_e_recusada(self):
        for ruim in (["m1"], "abc", ["m1", 2, None], ["m1", "x" * 81, None], ["m1", "m1", None]):
            status, _ = self.recusa("/api/start_game", {"player_names": JOGADORES, "membro_ids": ruim})
            self.assertEqual(400, status, ruim)

    def test_espacos_sobrando_no_nome_sao_retirados(self):
        self.game_id = self.iniciar(player_names=[" Ana ", "Bruno", "Célia"])["game_id"]
        self.assertEqual(["Ana", "Bruno", "Célia"], self.game()["player_names"])
        self.assertIn("Ana", self.game()["scores"])


class Ramsch(PartidaTestCase):
    def ramsch(self, **extra):
        return {**play("Ana", "ramsch", com_sem="", pontos_ramsch="50"), **extra}

    def test_no_empate_os_dois_perdem_os_pontos_inteiros(self):
        scores = self.game("calculate", self.ramsch(houve_empate=True, empates="Célia"))["scores"]
        self.assertEqual({"Ana": -100, "Bruno C.": 0, "Célia": -100}, scores)

    def assertRecusada(self, trecho, **extra):
        status, erro = self.recusa(f"/api/game/{self.game_id}/calculate", self.ramsch(**extra))
        self.assertEqual(400, status, extra)
        self.assertIn(trecho, erro)
        self.assertEqual([], self.game()["game_history"])

    def test_empate_exige_o_outro_jogador(self):
        for outro in ("", None, "Ana", "Zeca"):
            self.assertRecusada("empatou", houve_empate=True, empates=outro)

    def test_pontos_sao_obrigatorios(self):
        for pontos in ("", None, "0", "-5", "12,5", "121"):
            self.assertRecusada("pontos do Ramsch", pontos_ramsch=pontos)


if __name__ == "__main__":
    unittest.main()
