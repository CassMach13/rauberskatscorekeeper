"""Abre o site e a API neste computador com um banco em memória. Nada chega ao banco real.

Uso: python tests/servidor_local.py   →   http://localhost:5057/folhas.html
"""
import os

from flask import send_from_directory

from support import ROOT, FakeDb, load_app

app_module = load_app()
app_module.db = FakeDb()
for nome, situacao in (("Ana", "ativo"), ("Bruno", "ativo"), ("Célia", "ativo"), ("Davi", "visitante"), ("Elisa", "inativo")):
    app_module.db.collection("membros").add({"nome": nome, "apelidos": [nome[:3]], "situacao": situacao})


@app_module.app.route("/", defaults={"caminho": "index.html"})
@app_module.app.route("/<path:caminho>")
def arquivo(caminho):
    return send_from_directory(os.path.join(ROOT, "public"), caminho, max_age=0)


if __name__ == "__main__":
    app_module.app.run(port=5057)
