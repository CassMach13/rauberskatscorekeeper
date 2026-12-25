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


if __name__ == "__main__":
    unittest.main()
