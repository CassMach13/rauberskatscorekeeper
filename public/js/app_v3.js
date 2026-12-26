// public/js/app.js

// API URL - Change this for production if needed
// API URL - Relative path allows access from any network interface (localhost or IP)
const API_URL = '';
let currentGameId = null;
let currentGameState = null; // Store latest state for export
let partidaPendente = { corpo: null, id: null }; // Mesmo pedido de início repetido usa o mesmo id
let jogadaPendente = null; // Id da jogada enviada cuja resposta ainda não chegou

// DOM Elements
const startGameBtn = document.getElementById('start-game-btn');
const messageDiv = document.getElementById('message');
const setupScreen = document.getElementById('setup-screen');
const gameScreen = document.getElementById('game-screen');
const endScreen = document.getElementById('end-screen');
const calculateBtn = document.getElementById('calculate-btn');
const undoBtn = document.getElementById('undo-btn');
const endGameBtn = document.getElementById('end-game-btn');
const playAgainBtn = document.getElementById('play-again-btn');
const exportBtn = document.getElementById('export-btn'); // New
const finalResultsDiv = document.getElementById('final-results');

const newPlayForm = document.getElementById('new-play-form');
const comboJogador = document.getElementById('combo-jogador');
const comboJogo = document.getElementById('combo-jogo');

// --- Initialization ---

document.addEventListener('DOMContentLoaded', function () {
    // Initialize date pickers
    if (typeof flatpickr !== 'undefined') {
        flatpickr("#game-date", { dateFormat: "d/m/Y", defaultDate: "today", locale: "pt" });
        flatpickr("#start-time", { enableTime: true, noCalendar: true, dateFormat: "H:i", time_24hr: true, defaultDate: new Date() });
        flatpickr("#end-time", { enableTime: true, noCalendar: true, dateFormat: "H:i", time_24hr: true, defaultDate: "00:00" });
    }

    // Event Listeners
    startGameBtn.addEventListener('click', startGame);
    calculateBtn.addEventListener('click', calculateScore);
    undoBtn.addEventListener('click', undoLastMove);
    endGameBtn.addEventListener('click', endGame);
    playAgainBtn.addEventListener('click', () => {
        // Clear URL and reload to start fresh
        window.location.href = window.location.pathname;
    });
    exportBtn.addEventListener('click', exportResults);
    document.getElementById('folha-btn').addEventListener('click', () => {
        // A folha abre preenchida para conferir; nada é gravado antes de tocar em "Gravar" lá
        window.location.href = `folhas.html?partida=${encodeURIComponent(currentGameId)}`;
    });

    // Retomar jogos anteriores
    document.getElementById('resume-game-btn').addEventListener('click', () => openGame(currentGameId));
    document.getElementById('game-recent-games').addEventListener('click', showRecentGamesModal);
    document.getElementById('setup-recent-games').addEventListener('click', showRecentGamesModal);
    document.getElementById('recent-games-close').addEventListener('click', closeRecentGamesModal);
    document.getElementById('recent-games-modal').addEventListener('click', (e) => {
        if (e.target.id === 'recent-games-modal') closeRecentGamesModal(); // clique fora fecha
    });
    if (loadRecentGames().length > 0) {
        document.getElementById('setup-recent-games').style.display = 'block';
    }

    // Botão "voltar" do navegador/celular troca entre jogos pela URL
    window.addEventListener('popstate', () => {
        const id = new URLSearchParams(window.location.search).get('game_id');
        if (!id) window.location.reload();
        else if (id !== currentGameId) openGame(id, { push: false });
    });

    const exportHtmlBtn = document.getElementById('export-html-btn');
    if (exportHtmlBtn) {
        exportHtmlBtn.addEventListener('click', () => {
            console.log("Export HTML Clicked"); // Debug
            if (!currentGameState) {
                console.error("No currentGameState found!");
                return;
            }
            // Use the function defined later
            generateHTMLReportWrapper();
        });
    }

    // Form Interactions
    document.getElementById('num-players').addEventListener('change', togglePlayer4);
    comboJogo.addEventListener('change', updateFormVisibility);

    // Dynamic Form Updates (Defined here to be safe)
    // --- Form Visibility & Auto-Uncheck Logic ---
    const updateVisibility = () => updateFormVisibility();
    document.getElementById('combo-jogo').addEventListener('change', updateVisibility);

    // Checkbox dependency chains (Parent -> Children)
    const dependencies = {
        'check-schneider': ['check-schneider-anunciado', 'check-schwartz', 'check-schwartz-anunciado'],
        'check-schwartz': ['check-schwartz-anunciado'],
        'check-kontra': ['check-reh', 'check-bock', 'check-rursch'],
        'check-reh': ['check-bock', 'check-rursch'],
        'check-bock': ['check-rursch']
    };

    // Attach listeners
    Object.keys(dependencies).forEach(parentId => {
        const parent = document.getElementById(parentId);
        if (parent) {
            parent.addEventListener('change', () => {
                // If unchecked, uncheck all dependents
                if (!parent.checked) {
                    dependencies[parentId].forEach(childId => {
                        const child = document.getElementById(childId);
                        if (child) {
                            child.checked = false;
                            // Trigger change on child to propagate unchecks (e.g. unchecking Kontra unchecks Reh, which unchecks Bock...)
                            // However, since we defined the full chain for Kontra above, recursion isn't strictly needed if list is complete.
                            // But dispatching change assumes the children also have listeners if we used simple chains. 
                            // With the explicit lists above, direct uncheck is cleaner.
                        }
                    });
                }
                updateVisibility();
            });
        }
    });

    // Other inputs that affect visibility
    ['check-schneider', 'check-schwartz', 'check-kontra', 'check-reh', 'check-bock'].forEach(id => {
        const el = document.getElementById(id);
        // Avoid double attaching if handled above
        if (el && !dependencies[id]) el.addEventListener('change', updateVisibility);
    });

    // Explicit visibility update triggers for non-parents
    document.getElementById('check-houve-empate').addEventListener('change', updateVisibility);
    const checkHand = document.getElementById('check-hand');
    if (checkHand) checkHand.addEventListener('change', updateVisibility);

    comboJogador.addEventListener('change', (e) => updateTiePlayerDropdown(e.target.value));

    // Initial State
    updateFormVisibility();

    // Feature: Persistence via URL
    const urlParams = new URLSearchParams(window.location.search);
    const existingGameId = urlParams.get('game_id');
    if (existingGameId) {
        console.log("Found Game ID in URL:", existingGameId);
        currentGameId = existingGameId;
        fetchAndRenderGameState(existingGameId);
    } else {
        console.log("App initialized - No active game");
        oferecerCadastro();
    }
});


// --- Conversa com o servidor ---

const SEM_RESPOSTA = 'Não deu para falar com o servidor. Confira a internet e toque de novo: nada será contado em dobro.';

function novoId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
}

/** Com `corpo` envia (POST); sem ele, só consulta. Em caso de erro, `status` só existe se o servidor recusou. */
async function chamar(caminho, corpo) {
    const opcoes = corpo && {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(corpo)
    };
    let response, dados;
    try {
        response = await fetch(`${API_URL}${caminho}`, opcoes);
        dados = await response.json();
    } catch (e) {
        console.error('Sem resposta:', caminho, e);
        throw new Error(SEM_RESPOSTA);
    }
    if (response.ok) return dados;
    console.error('Recusado:', caminho, response.status, dados);
    if (response.status >= 500) throw new Error(SEM_RESPOSTA);
    throw Object.assign(new Error(dados.error || 'O servidor recusou o pedido.'), { status: response.status });
}


// --- Jogadores do cadastro do clube ---

const OUTRO_NOME = '+outro';
let membros = [];

/** Troca os campos de nome por listas do cadastro. Sem cadastro ou sem internet, os nomes são digitados. */
async function oferecerCadastro() {
    const campos = [1, 2, 3, 4].map(n => document.getElementById(`player${n}`));
    let digitou = false;
    campos.forEach(campo => campo.addEventListener('input', () => { digitou = true; }));
    try {
        membros = (await chamar('/api/membros')).filter(m => m.situacao !== 'inativo');
    } catch (e) {
        return;
    }
    if (!membros.length || digitou) return;

    campos.forEach((campo, i) => {
        const lista = document.createElement('select');
        lista.id = `membro${i + 1}`;
        lista.setAttribute('aria-label', `Jogador ${i + 1}`);
        lista.add(new Option('Escolha...', ''));
        membros.forEach(m => lista.add(new Option(m.situacao === 'visitante' ? `${m.nome} (visitante)` : m.nome, m.id)));
        lista.add(new Option('Outro nome...', OUTRO_NOME));
        const mostrarCampo = () => {
            campo.value = '';
            campo.style.display = lista.value === OUTRO_NOME ? 'block' : 'none';
        };
        lista.addEventListener('change', () => {
            mostrarCampo();
            if (lista.value === OUTRO_NOME) campo.focus();
        });
        campo.placeholder = 'Digite o nome';
        campo.style.marginTop = '6px';
        campo.before(lista);
        mostrarCampo();
    });
}

function jogadorEscolhido(n) {
    const lista = document.getElementById(`membro${n}`);
    const membro = lista && membros.find(m => m.id === lista.value);
    return membro ? { nome: membro.nome, id: membro.id }
        : { nome: document.getElementById(`player${n}`).value.trim(), id: null };
}


// --- Actions ---

async function startGame() {
    console.log("Starting game...");
    const numPlayers = parseInt(document.getElementById('num-players').value, 10);
    const jogadores = [1, 2, 3, 4].slice(0, numPlayers).map(jogadorEscolhido);

    if (jogadores.some(j => j.nome === '')) {
        showMessage('Falta escolher ou preencher o nome de um jogador.', 'error');
        return;
    }

    const gameDetails = {
        player_names: jogadores.map(j => j.nome),
        membro_ids: jogadores.map(j => j.id),
        date: document.getElementById('game-date').value,
        venue: document.getElementById('game-venue').value,
        table: document.getElementById('game-table').value,
        start_time: document.getElementById('start-time').value,
        end_time: document.getElementById('end-time').value
    };

    console.log("Game Details:", gameDetails);

    if (!gameDetails.venue || !gameDetails.date) {
        showMessage('Preencha a Data e a Sede.', 'error');
        return;
    }

    const corpo = JSON.stringify(gameDetails);
    if (partidaPendente.corpo !== corpo) partidaPendente = { corpo, id: novoId() };

    startGameBtn.disabled = true; // dois toques não podem criar duas partidas
    try {
        const { game_id } = await chamar('/api/start_game', { ...gameDetails, partida_id: partidaPendente.id });
        currentGameId = game_id;

        // Persistence: Update URL without reload
        const newUrl = `${window.location.pathname}?game_id=${currentGameId}`;
        window.history.pushState({ path: newUrl }, '', newUrl);

        await fetchAndRenderGameState(currentGameId);
    } catch (error) {
        showMessage(error.message, 'error');
    } finally {
        startGameBtn.disabled = false;
    }
}

async function calculateScore() {
    console.log("Calculating score...");
    // Disable button to prevent double clicks
    calculateBtn.disabled = true;
    calculateBtn.textContent = 'Calculando...';

    const dados = {
        jogador: document.getElementById('combo-jogador').value,
        jogo: document.getElementById('combo-jogo').value,
        com_sem: document.getElementById('combo-com-sem').value,
        pontos_ramsch: document.getElementById('input-pontos-ramsch').value,
        hand: document.getElementById('check-hand').checked,
        ouvert: document.getElementById('check-ouvert').checked,
        schneider: document.getElementById('check-schneider').checked,
        schneider_anunciado: document.getElementById('check-schneider-anunciado').checked,
        schwartz: document.getElementById('check-schwartz').checked,
        schwartz_anunciado: document.getElementById('check-schwartz-anunciado').checked,
        kontra: document.getElementById('check-kontra').checked,
        reh: document.getElementById('check-reh').checked,
        bock: document.getElementById('check-bock').checked,
        rursch: document.getElementById('check-rursch').checked,
        jungfrau: document.getElementById('check-jungfrau').checked,
        perdeu: document.getElementById('check-perdeu').checked,
        houve_empate: document.getElementById('check-houve-empate').checked,
        empates: document.getElementById('check-houve-empate').checked ? document.getElementById('combo-jogador-empate').value : null,
        info: {
            skat_empurrado: parseInt(document.getElementById('combo-skat-empurrado').value) || 0
        }
    };

    if (!dados.jogador || !dados.jogo) {
        alert('Selecione Jogador e Jogo.');
        calculateBtn.disabled = false;
        calculateBtn.textContent = 'Calcular Pontos';
        return;
    }

    // Validation for Com/Sem if visible
    const comSemVisible = document.getElementById('combo-com-sem').offsetParent !== null;
    if (comSemVisible && !dados.com_sem) {
        alert('Por favor, selecione "Com ou Sem".');
        calculateBtn.disabled = false;
        calculateBtn.textContent = 'Calcular Pontos';
        return;
    }

    const reenvio = jogadaPendente !== null;
    jogadaPendente = jogadaPendente || novoId();
    dados.jogada_id = jogadaPendente;

    try {
        const estado = await chamar(`/api/game/${currentGameId}/calculate`, dados);
        renderGameState(estado);

        const gravada = estado.game_history.find(j => j.jogada_id === dados.jogada_id) || {};
        const mudou = Object.keys(dados).some(campo => JSON.stringify(gravada[campo]) !== JSON.stringify(dados[campo]));
        if (reenvio && mudou) {
            showMessage('A jogada anterior já estava gravada e é ela que está no placar. Para trocar, use "Desfazer Último".', 'error');
        }
    } catch (error) {
        showMessage(error.message, 'error');
    } finally {
        // Re-enable button
        calculateBtn.disabled = false;
        calculateBtn.textContent = 'Calcular Pontos';
    }
}

async function undoLastMove() {
    if (!confirm('Desfazer a última jogada?')) return;

    undoBtn.disabled = true;
    try {
        // A quantidade que está na tela impede que um segundo toque desfaça outra jogada
        const jogadas = currentGameState.game_history.length;
        const estado = await chamar(`/api/game/${currentGameId}/undo`, { jogadas });
        renderGameState(estado);
        if (estado.game_history.length < jogadas) showMessage('Jogada desfeita!', 'success');
        else showMessage('O placar mudou em outro aparelho e foi atualizado aqui. Nada foi desfeito.', 'error');
    } catch (e) {
        showMessage(e.message, 'error');
    } finally {
        undoBtn.disabled = false;
    }
}

async function endGame() {
    if (!confirm('Finalizar o jogo?')) return;

    try {
        const finalState = await chamar(`/api/game/${currentGameId}/finish`, {});

        currentGameState = finalState;
        rememberGame(finalState, { ended: true });

        document.body.classList.remove('game-active'); // Disable fixed layout
        gameScreen.style.display = 'none';
        endScreen.style.display = 'block';
        window.scrollTo(0, 0);

        const scores = finalState.scores;
        const names = Object.keys(scores);
        const maxScore = Math.max(...Object.values(scores));
        const winners = names.filter(n => scores[n] === maxScore);

        let html = `<h3>Vencedor(es): ${winners.join(', ')} 🏆</h3>`;
        html += `<p>Score Máximo: ${maxScore}</p>`;

        // Pagamentos
        html += '<div style="margin-top: 20px; text-align: left; display: inline-block;"><h4>Pagamentos ao Caixa:</h4>';
        names.forEach(name => {
            if (!winners.includes(name)) {
                const diff = maxScore - scores[name];
                const pay = diff * 0.05;
                html += `<p>${name}: R$ ${pay.toFixed(2).replace('.', ',')}</p>`;
            }
        });
        html += '</div>';

        finalResultsDiv.innerHTML = html;

    } catch (e) {
        showMessage(e.message, 'error');
    }
}

function exportResults() {
    if (!currentGameId) return;
    // Simple JSON export for now
    fetch(`${API_URL}/api/game/${currentGameId}`)
        .then(r => r.json())
        .then(data => {
            const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `Rauberskat_Game_${currentGameId}.json`;
            a.click();
        });
}


// --- Jogos Recentes (retomar partida anterior) ---
// A partida continua salva no Firestore; guardamos neste aparelho só a lista de IDs
// dos últimos jogos para permitir voltar a eles mesmo depois de iniciar outro.

const RECENT_GAMES_KEY = 'rauberskat_recent_games';
const MAX_RECENT_GAMES = 15;

function loadRecentGames() {
    try {
        const list = JSON.parse(localStorage.getItem(RECENT_GAMES_KEY));
        return Array.isArray(list) ? list : [];
    } catch (e) {
        return [];
    }
}

function saveRecentGames(list) {
    try {
        localStorage.setItem(RECENT_GAMES_KEY, JSON.stringify(list.slice(0, MAX_RECENT_GAMES)));
    } catch (e) {
        console.warn('Não foi possível salvar jogos recentes:', e);
    }
}

function rememberGame(gameState, extra = {}) {
    if (!currentGameId || !gameState) return;
    const list = loadRecentGames().filter(g => g.id !== currentGameId);
    list.unshift({
        id: currentGameId,
        players: gameState.player_names || [],
        scores: gameState.scores || {},
        plays: (gameState.game_history || []).length,
        date: gameState.date || '',
        venue: gameState.venue || '',
        table: gameState.table || '',
        updated_at: Date.now(),
        ...extra
    });
    saveRecentGames(list);
}

function forgetGame(gameId) {
    saveRecentGames(loadRecentGames().filter(g => g.id !== gameId));
}

async function openGame(gameId, { push = true } = {}) {
    if (!gameId) return;
    try {
        const data = await chamar(`/api/game/${gameId}`);

        currentGameId = gameId;
        if (push) {
            const newUrl = `${window.location.pathname}?game_id=${gameId}`;
            window.history.pushState({ path: newUrl }, '', newUrl);
        }
        closeRecentGamesModal();
        renderGameState(data);
        window.scrollTo(0, 0);
    } catch (e) {
        if (e.status === 404) forgetGame(gameId);
        closeRecentGamesModal();
        showMessage(e.message || 'Erro ao carregar a partida.', 'error');
    }
}

function showRecentGamesModal() {
    const container = document.getElementById('recent-games-list');
    container.innerHTML = '';
    const games = loadRecentGames();
    const gameOpen = gameScreen.style.display !== 'none';

    if (games.length === 0) {
        container.innerHTML = '<p style="color:#aaa;">Nenhum jogo salvo neste aparelho.</p>';
    }

    games.forEach(g => {
        const isCurrent = gameOpen && g.id === currentGameId;
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'recent-game-item' + (isCurrent ? ' current' : '');

        const title = document.createElement('div');
        title.className = 'recent-game-title';
        title.textContent = g.players.join(' · ');
        const tag = document.createElement('span');
        tag.className = 'recent-game-tag ' + (isCurrent ? 'active' : (g.ended ? 'ended' : 'active'));
        tag.textContent = isCurrent ? 'ABERTO' : (g.ended ? 'FINALIZADO' : 'EM ANDAMENTO');
        title.appendChild(tag);

        const updated = new Date(g.updated_at).toLocaleString('pt-BR', {
            day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'
        });
        const meta = document.createElement('div');
        meta.className = 'recent-game-meta';
        meta.textContent = [g.date, g.venue, g.table, `${g.plays} jogadas`, `atualizado ${updated}`]
            .filter(Boolean).join(' · ');

        const scores = document.createElement('div');
        scores.className = 'recent-game-scores';
        scores.textContent = [...g.players]
            .sort((a, b) => (g.scores[b] || 0) - (g.scores[a] || 0))
            .map(name => `${name}: ${g.scores[name] || 0}`)
            .join('  |  ');

        item.append(title, meta, scores);
        if (isCurrent) {
            item.disabled = true;
        } else {
            item.addEventListener('click', () => {
                const label = g.players.join(', ');
                if (confirm(`Retomar o jogo de ${label}?`)) openGame(g.id);
            });
        }
        container.appendChild(item);
    });

    document.getElementById('recent-games-modal').style.display = 'flex';
}

function closeRecentGamesModal() {
    document.getElementById('recent-games-modal').style.display = 'none';
}


// --- Rendering & Logic ---

async function fetchAndRenderGameState(gameId) {
    try {
        renderGameState(await chamar(`/api/game/${gameId}`));
    } catch (e) {
        showMessage(e.message, 'error');
    }
}

function renderGameState(gameState) {
    currentGameState = gameState; // Update global state reference
    jogadaPendente = null; // A tela mostra o que está gravado: a próxima jogada é outra
    console.log("Rendering state:", gameState);
    rememberGame(gameState, { ended: Boolean(gameState.finished) });
    document.body.classList.add('game-active'); // Enable fixed layout
    setupScreen.style.display = 'none';
    endScreen.style.display = 'none';
    messageDiv.style.display = 'none';
    gameScreen.style.display = 'grid';

    document.getElementById('current-round').textContent = gameState.current_mode;
    document.getElementById('current-dealer').textContent = gameState.player_names[gameState.dealer_index];

    renderScoreboard(gameState);

    // Log
    const lastPlay = gameState.game_history.length > 0 ? gameState.game_history[gameState.game_history.length - 1] : null;
    if (lastPlay) {
        document.getElementById('last-play-log-container').style.display = 'block';
        renderLastPlayLog(lastPlay);
    } else {
        // Evita mostrar o log de outro jogo ao alternar entre partidas
        document.getElementById('last-play-log-container').style.display = 'none';
    }

    handleRamschDecision(gameState);
    populateDropdowns(gameState);

    newPlayForm.reset();
    updateFormVisibility();
}

function renderScoreboard(gameState) {
    const header = document.getElementById('scoreboard-header');
    const body = document.getElementById('scoreboard-body');
    header.innerHTML = '<th>#</th>';
    body.innerHTML = '';

    // Ranking Logic
    const playerScores = gameState.player_names.map(name => ({ name, score: gameState.scores[name] }));
    playerScores.sort((a, b) => b.score - a.score);

    const ranks = {};
    let currentRank = 1;

    playerScores.forEach((p, i) => {
        if (i > 0 && p.score < playerScores[i - 1].score) {
            currentRank++;
        }
        ranks[p.name] = currentRank;
    });

    gameState.player_names.forEach(name => {
        const th = document.createElement('th');
        const rank = ranks[name];
        const totalScore = gameState.scores[name] || 0;

        let scoreClass = 'score-zero';
        if (totalScore > 0) scoreClass = 'score-positive';
        if (totalScore < 0) scoreClass = 'score-negative';

        if (rank === 1) th.classList.add('rank-gold');
        else if (rank === 2) th.classList.add('rank-silver');
        else if (rank === 3) th.classList.add('rank-bronze');
        else th.classList.add('rank-other');

        th.innerHTML = `
            <div class="header-name">${name}</div>
            <div class="header-score ${scoreClass}">${totalScore}</div>
            <div class="player-rank">${rank}º</div>
        `;
        header.appendChild(th);
    });
    header.innerHTML += '<th>Spiel</th>';

    // Rows
    const initialScores = {};
    gameState.player_names.forEach(n => initialScores[n] = 0);
    let cumulative = { ...initialScores };

    gameState.game_history.forEach((play, idx) => {
        const points = play.result.points;
        const scorer = play.jogador;

        cumulative[scorer] += points;
        if (play.jogo === 'ramsch' && play.houve_empate && play.empates) {
            // Empates logic handles simple string or array in backend, adapt here ideally
            const empatePlayer = play.empates;
            cumulative[empatePlayer] += points;
        }

        const tr = document.createElement('tr');
        tr.innerHTML = `<td>${idx + 1}</td>`;

        const isEmpateScorer = (name) => play.jogo === 'ramsch' && play.houve_empate && play.empates === name;

        gameState.player_names.forEach(name => {
            const score = cumulative[name];
            const isScorer = name === scorer || isEmpateScorer(name);
            const scoreClass = score > 0 ? 'score-positive' : (score < 0 ? 'score-negative' : 'score-zero');
            const bgClass = isScorer ? ' highlight-scorer' : '';
            tr.innerHTML += `<td class="${scoreClass}${bgClass}">${score}</td>`;
        });

        // Spiel Column
        let spielText = (points > 0 ? '+' : '') + points;
        let suffix = '';
        if (play.round_mode === 'Bock') suffix = ' B';
        if (play.jogo === 'ramsch') {
            if (play.jogo === 'grand hand') {
                suffix = ' <span style="position: relative; display: inline-block; padding: 0 2px; background: linear-gradient(to top right, transparent calc(50% - 1px), #f00 calc(50% - 1px), #f00 calc(50% + 1px), transparent calc(50% + 1px));">GH</span>';
            } else {
                suffix = ' R';
            }
        }

        const spielClass = points > 0 ? 'score-positive' : 'score-negative';
        tr.innerHTML += `<td class="${spielClass}">${spielText}<span style="color:white; font-weight:normal">${suffix}</span></td>`;

        body.appendChild(tr);
    });

    // Robust Auto-scroll to bottom
    const tableContainer = document.querySelector('.scoreboard-card .table-responsive');
    if (tableContainer) {
        // Use double requestAnimationFrame to ensure layout is complete
        requestAnimationFrame(() => {
            requestAnimationFrame(() => {
                tableContainer.scrollTop = tableContainer.scrollHeight;
                console.log("Auto-scrolled scoreboard to:", tableContainer.scrollHeight);
            });
        });
    }
}

function renderLastPlayLog(play) {
    console.log("Rendering log for:", play);
    const el = document.getElementById('last-play-log');
    if (!play || !play.result) {
        el.innerHTML = '<em>Nenhuma jogada registrada.</em>';
        return;
    }

    const r = play.result;

    // Style mimicking CMD: Strict Monospace, tight lines
    const lineStyle = 'display: block; margin: 0; padding: 0; line-height: 1.3; font-family: "Consolas", "Monaco", "Courier New", monospace; font-size: 14px; color: #ccc; white-space: pre;';
    const indent = '&nbsp;&nbsp;&nbsp;';

    // Helper to generate a line
    const line = (content) => `<div style="${lineStyle}">${content}</div>`;

    let html = '';

    html += line(`🎯 Dealer: <span style="color:#fff">${play.dealer || '-'}</span>`);
    html += line(`🔄 Rodada: <span style="color:#fff">${play.round_mode || '-'}</span>`);
    html += line(`👤 Jogador: <span style="color:#fff">${play.jogador}</span>`);
    html += line(`🃏 Jogo: <span style="color:#fff">${play.jogo.toUpperCase()}</span>`);

    // Standard modifiers (Check ROOT properties, not info parameter)
    if (play.com_sem) {
        const val = parseInt(play.com_sem, 10);
        html += line(`${indent}📝 Com/Sem: ${val} (fator base: ${val + 1})`);
    }

    const item = (c, i, t) => c ? line(`${indent}${i} ${t}`) : '';

    html += item(play.hand, '✋', 'Hand (+1)');

    // Fix: Ouvert in Grand only logic
    if (play.ouvert) {
        if (play.jogo.toLowerCase().includes('grand')) {
            html += line(`${indent}👐 Ouvert (Base 36, Fator inalterado)`);
        } else {
            html += item(true, '👐', 'Ouvert (+1)');
        }
    }

    html += item(play.schneider, '🎯', 'Schneider (+1)');
    html += item(play.schneider_anunciado, '📢', 'Schneider anunciado (+1)');
    html += item(play.schwartz, '⚫', 'Schwarz (+1)');
    html += item(play.schwartz_anunciado, '📢', 'Schwarz anunciado (+1)');

    html += item(play.kontra, '⚔️', 'KONTRA!');
    html += item(play.reh, '🔥', 'REH!');
    html += item(play.bock, '💥', 'BOCK!');
    html += item(play.rursch, '🌪️', 'RURSCH!');
    html += item(play.jungfrau, '🛡️', 'Jüngfrau!');

    // Ramsch specifics
    if (play.jogo === 'ramsch') {
        if (play.houve_empate) {
            html += line(`${indent}🤝 Houve Empate (com ${play.empates})`);
        }
        // skat_empurrado IS inside info object structure in frontend submission
        if (play.info && play.info.skat_empurrado > 0) {
            html += line(`${indent}🃏 Skat Empurrado: ${play.info.skat_empurrado}x`);
        }
    }
    // Durchmarsch em Ramsch: exibir skat empurrado se houver
    if (play.jogo === 'durchmarsch' && play.round_mode === 'Ramsch') {
        if (play.info && play.info.skat_empurrado > 0) {
            html += line(`${indent}🃏 Skat Empurrado: ${play.info.skat_empurrado}x`);
        }
    }

    // Bock Active Logic
    if (play.round_mode === 'Bock' && play.jogo !== 'ramsch' && play.jogo !== 'null') {
        html += line(`${indent}🔥 Bock ativo (x2)`);
    }

    // Correct Lost Logic (Hand/Grand Hand = x-1, otherwise x-2)
    if (play.perdeu) {
        let isHand = play.hand || (play.jogo && play.jogo.toLowerCase().includes('grand hand'));
        if (isHand) {
            html += item(true, '❌', `PERDEU (fator x1)`);
        } else {
            html += item(true, '❌', `PERDEU (fator x2)`);
        }
    }

    html += line(`${indent}📝 Pontos base: ${r.base_score}`);
    html += line(`${indent}🔢 Fator Total: ${r.total_factor}`);

    const arrow = r.points >= 0 ? '➡️ ' : '➡️ ';
    const scoreColor = r.points >= 0 ? '#2ecc71' : '#e74c3c';
    html += line(`${indent}${arrow} <span style="color:${scoreColor}; font-weight:bold">Pontos finais para ${play.jogador}: ${r.points}</span>`);

    el.innerHTML = html;
}

function updateFormVisibility() {
    const game = document.getElementById('combo-jogo').value.toLowerCase();

    // Hide all initially
    document.querySelectorAll('[data-field]').forEach(el => el.style.display = 'none');

    const show = (ids) => ids.forEach(id => {
        const el = document.querySelector(`[data-field="${id}"]`);
        if (el) el.style.display = 'block';
    });

    if (['ouros', 'copas', 'espadas', 'paus', 'grand'].includes(game)) {
        show(['com_sem', 'hand', 'ouvert', 'schneider', 'kontra', 'perdeu']);

        if (document.getElementById('check-schneider').checked) show(['schneider_anunciado', 'schwartz']);
        if (document.getElementById('check-schwartz').checked) show(['schwartz_anunciado']);

        if (document.getElementById('check-kontra').checked) show(['reh']);
        if (document.getElementById('check-reh').checked) show(['bock']);
        if (document.getElementById('check-bock').checked) show(['rursch']);
    }
    else if (game === 'null' || game === 'null revolution') {
        const fields = ['kontra', 'perdeu'];
        if (game === 'null') fields.push('hand', 'ouvert');
        show(fields);

        if (document.getElementById('check-kontra').checked) show(['reh']);
        if (document.getElementById('check-reh').checked) show(['bock']);
        if (document.getElementById('check-bock').checked) show(['rursch']);
    }
    else if (game === 'ramsch') {
        show(['pontos_ramsch', 'jungfrau', 'houve_empate', 'skat_empurrado']);
        if (document.getElementById('check-houve-empate').checked) {
            show(['jogador_que_empatou']);
        }
    }
    else if (game === 'durchmarsch') {
        // Em rodada Ramsch, o skat pode ter sido empurrado → mostrar campo
        // Em rodada Bock, não há skat empurrado no Durchmarsch
        const currentRound = document.getElementById('current-round')?.textContent || '';
        if (currentRound === 'Ramsch') {
            show(['skat_empurrado']);
        }
    }
    else if (game === 'grand hand') {
        show(['com_sem', 'ouvert', 'schneider', 'kontra', 'perdeu']);

        // Secondary options logic (same as normal games)
        if (document.getElementById('check-schneider').checked) show(['schneider_anunciado', 'schwartz']);
        if (document.getElementById('check-schwartz').checked) show(['schwartz_anunciado']);

        if (document.getElementById('check-kontra').checked) show(['reh']);
        if (document.getElementById('check-reh').checked) show(['bock']);
        if (document.getElementById('check-bock').checked) show(['rursch']);
    }

    // Dynamic Label Update for "Perdeu"
    const isHand = document.getElementById('check-hand').checked || game.includes('grand hand');
    const perdeuLabel = document.querySelector('label[for="check-perdeu"]');
    if (perdeuLabel) {
        if (isHand) {
            perdeuLabel.textContent = "Jogador Perdeu (x-1)";
            perdeuLabel.style.color = "#d35400"; // Optional visual cue
        } else {
            perdeuLabel.textContent = "Jogador Perdeu (x-2)";
            perdeuLabel.style.color = ""; // Reset
        }
    }
}

let messageTimer = null;

function showMessage(msg, type) {
    messageDiv.textContent = msg;
    messageDiv.className = type; // 'error' or 'success'
    messageDiv.style.display = 'block';
    clearTimeout(messageTimer);
    messageTimer = setTimeout(() => messageDiv.style.display = 'none', type === 'error' ? 9000 : 4000);
}

// Helpers
function togglePlayer4() {
    const val = document.getElementById('num-players').value;
    const p4 = document.querySelector('[data-player-field="4"]');
    p4.style.display = val === '4' ? 'block' : 'none';
}

function updateTiePlayerDropdown(selectedPlayer) {
    const tieSelect = document.getElementById('combo-jogador-empate');
    tieSelect.innerHTML = '';
    tieSelect.add(new Option('Selecione...', ''));
    for (const { value } of comboJogador.options) {
        if (value && value !== selectedPlayer) tieSelect.add(new Option(value, value));
    }
}

// --- Export Logic ---

// O término fica em 00:00 quando ninguém preenche; nesse caso vale a hora em que a partida foi
// finalizada, desde que tenha sido na própria noite (até o meio-dia seguinte).
function horaDoTermino(estado) {
    const informado = estado.end_time;
    if (informado && informado !== '00:00') return informado;
    const fim = new Date(estado.finished_at || NaN);
    const [dia, mes, ano] = (estado.date || '').split('/').map(Number);
    const horas = (fim - new Date(ano, mes - 1, dia)) / 3600000;
    if (horas >= 0 && horas < 36) return fim.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
    return informado || '-';
}

// Wrapper to call from the main listener
function generateHTMLReportWrapper() {
    if (!currentGameState) return;
    const htmlContent = generateHTMLReport(currentGameState);
    const blob = new Blob([htmlContent], { type: 'text/html' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');

    const config = currentGameState; // data, sede, mesa e horários ficam salvos na partida

    // Helper to safe string for filename (Allow dots now)
    const safeStr = (str) => (str || '').toString().trim().replace(/[^a-zA-Z0-9\- \.]/g, '').replace(/\s+/g, ' ');

    // Date: DD.MM.YYYY
    let dateRaw = config.date || new Date().toLocaleDateString('pt-BR');
    let dateVal = safeStr(dateRaw.replace(/\//g, '.').replace(/-/g, '.'));

    const venueVal = safeStr(config.venue || document.getElementById('game-venue')?.value || 'padrao');

    // Table: Ensure it looks like "Mesa 1"
    let rawTable = config.table || document.getElementById('game-table')?.value || '1';
    let tableVal = safeStr(rawTable);
    if (!tableVal.toLowerCase().startsWith('mesa')) {
        tableVal = `Mesa ${tableVal}`;
    }

    // Times: Remove colon, e.g. 17:37 -> 1737 (User example style)
    const formatTime = (t) => safeStr(t).replace(':', '').replace('h', '');

    const startVal = formatTime(config.start_time || document.getElementById('start-time')?.value || '00:00');
    const endVal = formatTime(horaDoTermino(config));

    // Format: Resultado_Skat_08.12.2025_Sede_Perzl_Mesa 1_Inicio_1737_Termino_0000.html
    a.download = `Resultado_Skat_${dateVal}_Sede_${venueVal}_${tableVal}_Inicio_${startVal}_Termino_${endVal}.html`;
    a.href = url;
    a.click();
    URL.revokeObjectURL(url);
}

function generateHTMLReport(gameState) {
    // 1. Calculate Finals
    const playerScores = gameState.player_names.map(name => ({ name, score: gameState.scores[name] }));
    playerScores.sort((a, b) => b.score - a.score);
    const winner = playerScores[0];

    // 2. Build History HTML
    let historyRows = '';
    let summaryRows = '';

    // Re-calculate cumulative for table
    const initialScores = {};
    gameState.player_names.forEach(n => initialScores[n] = 0);
    let cumulative = { ...initialScores };

    gameState.game_history.forEach((play, idx) => {
        // --- Summary Table Row ---
        const points = play.result.points;
        const scorer = play.jogador;
        const empatou = play.jogo === 'ramsch' && play.houve_empate ? play.empates : null;
        cumulative[scorer] += points;
        if (empatou) cumulative[empatou] += points;

        let cells = `<td>${idx + 1}</td>`;
        gameState.player_names.forEach(name => {
            const score = cumulative[name];
            const scoreClass = score > 0 ? 'positive-score' : (score < 0 ? 'negative-score' : '');

            // Use subtle dark mode highlight instead of bright yellow
            const pontuou = name === scorer || name === empatou;
            const style = pontuou ? 'background-color: rgba(255, 255, 255, 0.1);' : '';
            const bold = pontuou ? 'font-weight:bold;' : '';

            cells += `<td style="${style} ${bold}" class="${scoreClass}">${score}</td>`;
        });

        let spielSuffix = '';
        if (play.round_mode === 'Bock') spielSuffix = ' B';
        if (play.round_mode === 'Ramsch') spielSuffix = ' R';
        const spielClass = points > 0 ? 'positive-score' : 'negative-score';
        cells += `<td class="bold-text ${spielClass}">${points > 0 ? '+' : ''}${points}${spielSuffix}</td>`;

        summaryRows += `<tr>${cells}</tr>`;

        // --- Details History Block ---
        let details = `Resultado da Última Jogada:<br>Jogador: ${play.jogador}<br>Jogo: ${play.jogo.toUpperCase()}<br>`;
        if (empatou) details += `Empatou com: ${empatou} (os dois levam os mesmos pontos)<br>`;
        if (play.com_sem) details += `Com/Sem: ${play.com_sem}<br>`;

        if (play.hand) details += `Hand (+1)<br>`;
        if (play.ouvert) {
            if (play.jogo.toLowerCase().includes('grand')) {
                details += `Ouvert (Base 36)<br>`;
            } else {
                details += `Ouvert (+1)<br>`;
            }
        }
        if (play.schneider) details += `Schneider (+1)<br>`;
        if (play.schwartz) details += `Schwarz (+1)<br>`;
        if (play.kontra) details += `KONTRA!<br>`;
        if (play.reh) details += `REH!<br>`;
        if (play.bock) details += `BOCK!<br>`;

        // Correct Lost Logic (Hand/Grand Hand = x-1, otherwise x-2)
        if (play.perdeu) {
            let isHand = play.hand || (play.jogo && play.jogo.toLowerCase().includes('grand hand'));
            if (isHand) {
                details += `PERDEU (fator x1)<br>`;
            } else {
                details += `PERDEU (fator x2)<br>`;
            }
        }

        details += `Pontuação Base: ${play.result.base_score}<br>`;
        details += `Fator Total: ${play.result.total_factor}<br>`;
        details += `Pontos Finais: ${points}<br>`;

        historyRows += `
            <div class='jogada'>
                <div class='jogada-header'>Jogada ${idx + 1}: ${play.jogador} - ${play.jogo.toUpperCase()}</div>
                <div class='detalhe'>${details}</div>
            </div>`;
    });

    // 3. Build Placar HTML with Ranking & Calculate Pot
    let placarHtml = '';
    const winnerScore = winner.score;
    let paymentHtml = '';
    let totalPot = 0;

    // Rank Map for Header Logic
    const rankMap = {};
    let currentRank = 1;
    playerScores.forEach((p, i) => {
        if (i > 0 && p.score < playerScores[i - 1].score) {
            currentRank++;
        }
        rankMap[p.name] = currentRank;
    });

    playerScores.forEach((p, index) => {
        const isWinner = p.score === winnerScore;
        const colorClass = isWinner ? 'vencedor' : '';
        const rank = rankMap[p.name];

        // Ranking Display
        let medal = '';
        if (rank === 1) medal = '🥇 ';
        if (rank === 2) medal = '🥈 ';
        if (rank === 3) medal = '🥉 ';

        placarHtml += `<div class='placar-item ${colorClass}'>${medal}<strong>${rank}º Lugar:</strong> ${p.name} (${p.score} pontos)</div>`;

        // Payment Calculation (Diff from winner * 0.05)
        if (!isWinner) {
            const diff = winnerScore - p.score;
            const payment = diff * 0.05;
            totalPot += payment;
            paymentHtml += `<div class='pagamento-item'>${p.name}: <span class="negative-score">- R$ ${payment.toFixed(2).replace('.', ',')}</span> (Diferença: ${diff} pts)</div>`;
        } else {
            paymentHtml += `<div class='pagamento-item vencedor'>${p.name}: <span class="positive-score">Vencedor (Isento)</span></div>`;
        }
    });

    // 4. Header Columns for Table (With Rank Colors)
    let tableHeaders = '<th>#</th>';
    gameState.player_names.forEach(name => {
        const r = rankMap[name];
        let rankClass = 'rank-other';
        if (r === 1) rankClass = 'rank-gold';
        if (r === 2) rankClass = 'rank-silver';
        if (r === 3) rankClass = 'rank-bronze';

        tableHeaders += `<th class="${rankClass}">${name}</th>`;
    });
    tableHeaders += '<th>Spiel</th>';

    // 5. Config Details
    const config = gameState;
    const date = config.date || new Date().toLocaleDateString('pt-BR');

    const detailsHtml = `
        <div><strong>Data:</strong> ${date}</div>
        <div><strong>Nome da Mesa:</strong> ${config.table || document.getElementById('game-table')?.value || '-'}</div>
        <div><strong>Sede:</strong> ${config.venue || document.getElementById('game-venue')?.value || '-'}</div>
        <div><strong>Início:</strong> ${config.start_time || document.getElementById('start-time')?.value || '-'}</div>
        <div><strong>Término:</strong> ${horaDoTermino(config)}</div>
    `;

    return `
        <!DOCTYPE html>
        <html lang="pt-BR">
        <head>
            <meta charset="UTF-8">
            <title>Relatório da Partida de Räuberskat</title>
            <style>
                body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; margin: 20px; background-color: #121212; color: #e0e0e0; }
                h1, h2 { color: #fff; border-bottom: 1px solid #444; padding-bottom: 10px; text-align: center; }
                .container { background-color: #1e1e1e; padding: 30px; border-radius: 8px; box-shadow: 0 4px 10px rgba(0,0,0,0.5); max-width: 1000px; margin: 0 auto; border: 1px solid #333; }
                
                .placar, .pagamentos { margin-bottom: 30px; background: #252525; padding: 15px; border-radius: 5px; border: 1px solid #444;}
                .placar-item, .pagamento-item { padding: 10px; border-bottom: 1px solid #333; font-size: 1.1em; }
                .placar-item:last-child, .pagamento-item:last-child { border-bottom: none; }
                
                .vencedor { font-weight: bold; color: #2ecc71; }
                
                .jogada { border: 1px solid #444; border-radius: 5px; padding: 15px; margin-bottom: 10px; background-color: #252525; }
                .jogada-header { font-weight: bold; font-size: 1.05em; margin-bottom: 8px; color: #ccc; border-left: 4px solid #3498db; padding-left: 8px; }
                .detalhe { margin-left: 15px; line-height: 1.4; font-size: 0.95em; color: #aaa; }
                
                table.resumo { width: 100%; border-collapse: collapse; margin-bottom: 20px; font-size: 0.95em; table-layout: fixed; }
                table.resumo th, table.resumo td { border: 1px solid #444; padding: 10px; text-align: center; color: #ddd; }
                table.resumo th { background-color: #2c2c2c; font-weight: bold; text-transform: uppercase; font-size: 1.1em; }
                
                /* Rank Colors in Headers */
                th.rank-gold { color: #ffd700 !important; text-shadow: 0 0 5px rgba(255, 215, 0, 0.4); }
                th.rank-silver { color: #e0e0e0 !important; text-shadow: 0 0 5px rgba(255, 255, 255, 0.2); }
                th.rank-bronze { color: #cd7f32 !important; }
                th.rank-other { color: #7f8c8d !important; opacity: 0.8; }

                .positive-score { color: #4ade80 !important; font-weight: bold; }
                .negative-score { color: #f87171 !important; font-weight: bold; }
                .bold-text { font-weight: bold; color: #fff; }
                
                .total-pot { margin-top: 15px; font-size: 1.2em; font-weight: bold; text-align: right; color: #4ade80; border-top: 2px solid #555; padding-top: 10px;}
                
                .detalhes-partida { background: #252525; padding: 15px; border-radius: 5px; margin-bottom: 20px; border: 1px solid #444; display: grid; grid-template-columns: 1fr 1fr; gap: 10px;}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>Relatório da Partida de Räuberskat</h1>
                <div class='detalhes-partida'>
                    ${detailsHtml}
                </div>
                
                <h2>Placar Final</h2>
                <div class='placar'>${placarHtml}</div>

                <h2>Pagamentos ao Caixa (Rateio)</h2>
                <div class='pagamentos'>
                    ${paymentHtml}
                    <div class="total-pot">Total Arrecadado: R$ ${totalPot.toFixed(2).replace('.', ',')}</div>
                </div>
                
                <h2>Resumo da Partida</h2>
                <table class='resumo'>
                    <thead><tr>${tableHeaders}</tr></thead>
                    <tbody>${summaryRows}</tbody>
                </table>

                <h2>Histórico Detalhado</h2>
                ${historyRows}
            </div>
        </body>
        </html>`;
}

function populateDropdowns(gameState) {
    const comboJogador = document.getElementById('combo-jogador');
    const comboJogo = document.getElementById('combo-jogo');

    // Players
    comboJogador.innerHTML = '<option value="">Selecione...</option>';
    let activePlayers = [...gameState.player_names];
    if (gameState.num_players === 4) {
        activePlayers.splice(gameState.dealer_index, 1); // Dealer sits out
    }
    activePlayers.forEach(name => {
        comboJogador.add(new Option(name, name));
    });
    updateTiePlayerDropdown('');

    // Games
    const bockGames = ["", "ouros", "copas", "espadas", "paus", "null", "grand", "null revolution", "durchmarsch", "ramsch"];
    const ramschGames = ["", "ramsch", "grand hand", "durchmarsch"];
    const list = gameState.current_mode === 'Bock' ? bockGames : ramschGames;

    comboJogo.innerHTML = '';
    list.forEach(g => {
        if (!g) comboJogo.add(new Option('Selecione Jogo...', ''));
        else comboJogo.add(new Option(g.charAt(0).toUpperCase() + g.slice(1), g));
    });
}

// Ramsch Decision Logic (Simulate modal)
async function handleRamschDecision(gameState) {
    if (gameState.awaiting_ramsch_decision && gameState.ramsch_candidates.length > 0) {
        const names = gameState.ramsch_candidates.join(' e ');
        const accept = confirm(`${names}: Deseja nova rodada de Ramsch?`);

        // Aceitar vale para todos de uma vez; uma recusa basta para voltar ao Bock
        const decisao = accept
            ? { jogador: 'todos', deseja_nova_rodada: true, decisao_em_grupo: true }
            : { jogador: gameState.ramsch_candidates[0], deseja_nova_rodada: false };
        try {
            renderGameState(await chamar(`/api/game/${currentGameId}/decide_ramsch`, decisao));
        } catch (e) {
            if (confirm(`${e.message}\n\nPerguntar de novo?`)) handleRamschDecision(gameState);
        }
    }
}
