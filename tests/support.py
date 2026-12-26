"""Apoio aos testes: um Firestore em memória, para nunca tocar no banco real."""
import datetime
import io
import itertools
import os
import pickle
import sys
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_DOCUMENT_BYTES = 1_048_576  # limite do Firestore por documento


def firestore_size(value):
    """Tamanho segundo https://firebase.google.com/docs/firestore/storage-size"""
    if value is None or isinstance(value, bool):
        return 1
    if isinstance(value, (int, float, datetime.datetime)):
        return 8
    if isinstance(value, str):
        return len(value.encode("utf-8")) + 1
    if isinstance(value, dict):
        return sum(firestore_size(k) + firestore_size(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return sum(firestore_size(v) for v in value)
    raise TypeError(f"Firestore não aceita {type(value)}")


class DocumentTooLarge(Exception):
    pass


class FakeSnapshot:
    def __init__(self, saved, doc_id=None):
        self._saved = saved
        self.id = doc_id

    @property
    def exists(self):
        return self._saved is not None

    def to_dict(self):
        return pickle.loads(self._saved) if self.exists else None


class FakeDocument:
    def __init__(self, store, doc_id):
        self._store = store
        self.id = doc_id

    def _write(self, data):
        size = firestore_size(data) + 32
        if size > MAX_DOCUMENT_BYTES:
            raise DocumentTooLarge(f"{size} bytes")
        self._store[self.id] = pickle.dumps(data)  # cópia isolada, como num banco real

    def get(self):
        return FakeSnapshot(self._store.get(self.id), self.id)

    def set(self, data):
        self._write(data)

    def update(self, changes):
        if self.id not in self._store:
            raise KeyError(f"documento {self.id} não existe")
        self._write({**self.get().to_dict(), **changes})


class FakeCollection:
    def __init__(self, store):
        self._store = store
        self._ids = (f"jogo{n}" for n in itertools.count(1))

    def document(self, doc_id):
        return FakeDocument(self._store, doc_id)

    def add(self, data):
        ref = self.document(next(self._ids))
        ref.set(data)
        return None, ref

    def stream(self):
        return iter([FakeSnapshot(saved, doc_id) for doc_id, saved in self._store.items()])


class FakeDb:
    def __init__(self):
        self._collections = {}

    def collection(self, name):
        return self._collections.setdefault(name, FakeCollection({}))


def load_app():
    """Importa o app com a biblioteca do Firebase simulada: sem rede e sem credencial."""
    sys.path.insert(0, ROOT)
    os.environ.pop("FIREBASE_CREDENTIALS", None)
    with mock.patch.dict(sys.modules, {"firebase_admin": mock.MagicMock()}):
        with redirect_stdout(io.StringIO()):
            import app as app_module
    return app_module


def play(jogador, jogo="copas", **extra):
    """Uma jogada com os mesmos campos que a tela envia."""
    dados = {
        "jogador": jogador, "jogo": jogo, "com_sem": "1", "pontos_ramsch": "",
        "hand": False, "ouvert": False, "schneider": False, "schneider_anunciado": False,
        "schwartz": False, "schwartz_anunciado": False, "kontra": False, "reh": False,
        "bock": False, "rursch": False, "jungfrau": False, "perdeu": False,
        "houve_empate": False, "empates": None, "info": {"skat_empurrado": 0},
    }
    dados.update(extra)
    return dados
