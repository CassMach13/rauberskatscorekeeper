import os
import re
import json
from datetime import datetime, timezone
import firebase_admin
from firebase_admin import credentials, firestore
from flask import Flask, request, jsonify
from folhas_api import criar_rotas
from rauberskat_backend_oficial import JogadaInvalida, RauberskatScorekeeper
from flask_cors import CORS

# --- Inicialização do Firebase ---
db = None  # Inicializa db como None para evitar NameError
try:
    # Tenta carregar as credenciais da variável de ambiente (Vercel/Produção)
    firebase_creds_json = os.environ.get('FIREBASE_CREDENTIALS')

    if firebase_creds_json:
        print(f"DEBUG: Encontrei FIREBASE_CREDENTIALS (len={len(firebase_creds_json)})")
        # Carrega do JSON na variável de ambiente
        cred_dict = json.loads(firebase_creds_json)
        cred = credentials.Certificate(cred_dict)
    elif os.path.exists("firebase-credentials.json"):
        print("DEBUG: Usando arquivo local firebase-credentials.json")
        # Fallback para arquivo local (Desenvolvimento)
        cred = credentials.Certificate("firebase-credentials.json")
    else:
        print("CRÍTICO: Nenhuma credencial do Firebase encontrada (Env ou Arquivo)!")
        cred = None

    if cred:
        try:
            firebase_admin.get_app()
        except ValueError:
            firebase_admin.initialize_app(cred)
        
        db = firestore.client()
        print("SUCESSO: Firebase conectado!")
except Exception as e:
    print(f"ERRO FATAL ao iniciar Firebase: {str(e)}")
    import traceback
    traceback.print_exc()

# --- Inicialização do Flask ---
# --- Inicialização do Flask ---
# Na Vercel, o Flask serve apenas a API. Arquivos estáticos são servidos pela CDN.
app = Flask(__name__)

# --- Configuração do CORS ---
# Isso permite que requisições de qualquer origem acessem a API do jogo ao vivo.
# As rotas de membros e folhas ficam de fora: só a própria página do clube as usa.
CORS(app, resources={r"/api/(start_game|game/.*)": {"origins": "*"}})

# --- Folhas do clube (membros e folhas de papel) ---
app.register_blueprint(criar_rotas(lambda: db))

# --- Rotas da API ---
# A rota '/' (index) foi removida pois o Vercel servirá o index.html da pasta public automaticamente.

PARTIDA_ID = re.compile(r"[A-Za-z0-9-]{16,64}")

@app.route('/api/start_game', methods=['POST'])
def start_game():
    """
    Cria uma nova partida no Firestore.
    Recebe: {"player_names": ["Nome1", ...], "date": "...", "venue": "...", ...}
    "partida_id" é opcional: repetir o pedido com o mesmo valor não cria outra partida.
    "membro_ids" é opcional: o cadastro de cada jogador, na mesma ordem dos nomes.
    Retorna: {"game_id": "ID_DA_NOVA_PARTIDA"}
    """
    data = request.get_json()
    player_names = data.get('player_names')

    if not isinstance(player_names, list) or len(player_names) not in [3, 4]:
        return jsonify({"error": "A lista de jogadores é inválida."}), 400
    if not all(isinstance(name, str) and name.strip() for name in player_names):
        return jsonify({"error": "Preencha o nome de todos os jogadores."}), 400
    player_names = [name.strip() for name in player_names]
    # O placar é guardado por nome: dois iguais dividiriam a mesma pontuação
    if len({name.casefold() for name in player_names}) < len(player_names):
        return jsonify({"error": "Cada jogador precisa de um nome diferente."}), 400

    # Quem é cada jogador no cadastro do clube; None para quem não está nele
    membro_ids = data.get('membro_ids', [None] * len(player_names))
    conhecidos = [m for m in membro_ids if m is not None] if isinstance(membro_ids, list) else None
    if (conhecidos is None or len(membro_ids) != len(player_names)
            or not all(isinstance(m, str) and 0 < len(m) <= 80 for m in conhecidos)
            or len(set(conhecidos)) != len(conhecidos)):
        return jsonify({"error": "A lista de membros é inválida."}), 400

    partida_id = data.get('partida_id')
    if partida_id is not None and not (isinstance(partida_id, str) and PARTIDA_ID.fullmatch(partida_id)):
        return jsonify({"error": "Identificação da partida inválida."}), 400

    # Cria o estado inicial do jogo
    initial_state = {
        "player_names": player_names,
        "num_players": len(player_names),
        "membro_ids": membro_ids,
        "scores": {name: 0 for name in player_names},
        "current_mode": "Bock",
        "dealer_index": 0,
        "game_history": [],
        "previous_states": [],
        # Novos campos de detalhes da partida
        "date": data.get("date"),
        "venue": data.get("venue"),
        "table": data.get("table"),
        "start_time": data.get("start_time"),
        "end_time": data.get("end_time"),
        # Outros campos de estado do jogo
        "bock_rounds_played": 0,
        "ramsch_rounds_played": 0,
        "last_game_name": "",
        "ramsch_losses": {name: 0 for name in player_names},
        "ramsch_scores_count": {name: 0 for name in player_names},
        "ramsch_ramsch_count": 0,
        "dealer_turns_count": {name: 0 for name in player_names},
        "last_scoring_player": None,
        "awaiting_ramsch_decision": False,
        "ramsch_candidates": [],
        "last_was_bonus": False,
        "finished": False,
        "finished_at": None,
    }

    # Adiciona o novo documento de partida ao Firestore
    if partida_id:
        game_ref = db.collection('partidas').document(partida_id)
        if game_ref.get().exists:
            return jsonify({"game_id": partida_id}), 200
        game_ref.set(initial_state)
    else:
        _, game_ref = db.collection('partidas').add(initial_state)
    
    # --- Log de Confirmação no Terminal ---
    print("\n" + "="*60)
    print("🎮 JOGO INICIADO!")
    print(f"👥 Jogadores: {', '.join(initial_state['player_names'])}")
    print(f"🔄 Rodada inicial: {initial_state['current_mode']}")
    # O dealer inicial é sempre o jogador no índice 0
    print(f"🎯 Dealer inicial: {initial_state['player_names'][0]}")
    print("="*60 + "\n")

    return jsonify({"game_id": game_ref.id}), 201

@app.route('/api/game/<game_id>/calculate', methods=['POST'])
def calculate(game_id):
    """
    Calcula a pontuação para uma jogada.
    Recebe: dados da jogada (mesmo formato que o frontend enviava antes)
    "jogada_id" é opcional: a mesma jogada enviada de novo não conta duas vezes.
    Retorna: estado atualizado do jogo.
    """
    try:
        scorekeeper = RauberskatScorekeeper(db, game_id)
        dados_jogada = request.get_json()

        jogada_id = dados_jogada.get("jogada_id")
        if jogada_id and any(j.get("jogada_id") == jogada_id for j in scorekeeper.game_history):
            return jsonify(scorekeeper.game_ref.get().to_dict()), 200
        
        # 1. Calcula a pontuação da jogada
        scorekeeper.calculate_score(dados_jogada)
        # 2. Verifica se a rodada deve mudar (ou se deve esperar uma decisão)
        scorekeeper.check_mode_transition()
        # 3. Avança o dealer (a menos que uma decisão esteja pendente)
        if not scorekeeper.awaiting_ramsch_decision:
            scorekeeper.next_dealer()
        
        scorekeeper._save_state() # Salva todas as alterações no banco de dados
        # Carrega o estado final para retornar ao frontend
        final_state = scorekeeper.game_ref.get().to_dict()
        return jsonify(final_state), 200

    except JogadaInvalida as e:
        return jsonify({"error": str(e)}), 400
    except ValueError as e:
        return jsonify({"error": str(e)}), 404 # Jogo não encontrado
    except Exception as e:
        return jsonify({"error": f"Erro interno: {str(e)}"}), 500

@app.route('/api/game/<game_id>/undo', methods=['POST'])
def undo(game_id):
    """
    Desfaz a última jogada.
    "jogadas" é opcional: quantas jogadas a tela mostrava. Se já mudou, nada é desfeito.
    Retorna: estado atualizado do jogo.
    """
    try:
        scorekeeper = RauberskatScorekeeper(db, game_id)
        vistas = (request.get_json(silent=True) or {}).get("jogadas")
        if vistas is not None and vistas != len(scorekeeper.game_history):
            return jsonify(scorekeeper.game_ref.get().to_dict()), 200
        if scorekeeper.undo_last_game():
            restored_state = scorekeeper.game_ref.get().to_dict()
            return jsonify(restored_state), 200
        else:
            return jsonify({"error": "Não há jogadas para desfazer."}), 400
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Erro interno: {str(e)}"}), 500

@app.route('/api/game/<game_id>/finish', methods=['POST'])
def finish(game_id):
    """
    Registra que a partida terminou. Uma nova jogada ou "desfazer" a reabre.
    Retorna: estado final do jogo.
    """
    try:
        game_ref = db.collection('partidas').document(game_id)
        game_data = game_ref.get().to_dict()
        if not game_data:
            return jsonify({"error": "Partida não encontrada."}), 404
        if not game_data.get("finished"):
            game_ref.update({"finished": True, "finished_at": datetime.now(timezone.utc)})
        return jsonify(game_ref.get().to_dict()), 200
    except Exception as e:
        return jsonify({"error": f"Erro interno: {str(e)}"}), 500

@app.route('/api/game/<game_id>', methods=['GET'])
def get_game_state(game_id):
    """
    Obtém o estado atual de uma partida.
    Retorna: estado atual do jogo.
    """
    try:
        game_ref = db.collection('partidas').document(game_id)
        game_data = game_ref.get().to_dict()
        if not game_data:
            return jsonify({"error": "Partida não encontrada."}), 404
        return jsonify(game_data), 200
    except Exception as e:
        return jsonify({"error": f"Erro interno: {str(e)}"}), 500

@app.route('/api/game/<game_id>/decide_ramsch', methods=['POST'])
def decide_ramsch(game_id):
    """
    Processa a decisão de um jogador sobre iniciar uma nova rodada de Ramsch.
    Recebe: {"jogador": "NomeDoJogador", "deseja_nova_rodada": true/false}
    Retorna: estado atualizado do jogo.
    """
    try:
        scorekeeper = RauberskatScorekeeper(db, game_id)
        data = request.get_json()
        jogador = data.get('jogador')
        deseja_nova_rodada = data.get('deseja_nova_rodada', False)
        decisao_em_grupo = data.get('decisao_em_grupo', False)

        scorekeeper.processar_decisao_ramsch(jogador, deseja_nova_rodada, decisao_em_grupo)
        
        # O método processar_decisao_ramsch já salva o estado, então apenas o retornamos.
        final_state = scorekeeper.game_ref.get().to_dict()
        return jsonify(final_state), 200
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": f"Erro interno: {str(e)}"}), 500

if __name__ == '__main__':
    # O host='0.0.0.0' torna o servidor acessível na sua rede local
    app.run(host='0.0.0.0', port=5000, debug=True)
