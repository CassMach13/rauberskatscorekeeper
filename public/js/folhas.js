/* Página "Folhas do clube".
 * Todas as contas e avisos vêm do servidor (/api/folhas/conferir); aqui só se digita e se mostra.
 * Dados digitados entram na página sempre como texto, nunca como HTML. */
(function () {
    'use strict';

    const MESAS = ['Mesa 1', 'Mesa 2', 'Mesa 3', 'Mesa 4', 'Mesa Campeã', 'Mesa Segundos', 'Mesa Terceiros', 'Mesa Perdedora'];
    const TIPOS = [['B', 'Bock'], ['R', 'Ramsch'], ['G', 'Grand']];
    const DURCHMARSCH = [120, 240, 480, 960];
    const naRodadaDeBock = tipo => tipo === 'B' || tipo === 'BR';  // BR: Ramsch em dobro, quando ninguém assume o jogo
    const ehRamsch = tipo => tipo === 'R' || tipo === 'BR';
    const SITUACOES = { ativo: 'Ativo', visitante: 'Visitante', inativo: 'Inativo' };
    const RASCUNHO = 'folhas_rascunho';
    const NOVO_MEMBRO = '+novo';

    const $ = id => document.getElementById(id);
    let membros = [];
    let folhas = [];
    let folha = null;        // a folha aberta no editor
    let salva = null;        // {id, revisao, situacao} quando ela já existe no banco
    let conferencia = null;  // última resposta do servidor para a folha aberta
    let falha = '';          // por que a última conferência não chegou
    let pedido = 0;          // numera as conferências, para ignorar resposta atrasada
    let espera = null;
    let sumir = null;
    let gravando = false;

    // --- Utilidades ---------------------------------------------------------

    function el(tag, props = {}, ...filhos) {
        const no = document.createElement(tag);
        for (const [nome, valor] of Object.entries(props)) {
            if (nome.startsWith('on')) no.addEventListener(nome.slice(2), valor);
            else if (nome === 'class') no.className = valor;
            else if (nome.includes('-')) no.setAttribute(nome, valor);
            else no[nome] = valor;
        }
        no.append(...filhos.filter(f => f !== null && f !== undefined && f !== false));
        return no;
    }

    const botao = (rotulo, onclick, props = {}) => el('button', { type: 'button', onclick, ...props }, rotulo);
    const numero = v => (v < 0 ? '−' + -v : String(v));
    const reais = c => `R$ ${Math.floor(c / 100)},${String(c % 100).padStart(2, '0')}`;
    const dataCurta = iso => (iso ? iso.split('-').reverse().join('/') : 'sem data');
    const cor = v => (v > 0 ? 'positivo' : v < 0 ? 'negativo' : '');

    async function api(metodo, caminho, corpo) {
        let resposta;
        try {
            resposta = await fetch('/api' + caminho, {
                method: metodo,
                headers: corpo ? { 'Content-Type': 'application/json' } : {},
                body: corpo ? JSON.stringify(corpo) : undefined,
            });
        } catch (e) {
            throw Object.assign(new Error('Sem conexão com o servidor. Tente de novo em instantes.'), { status: 0, dados: {} });
        }
        const dados = await resposta.json().catch(() => ({}));
        if (!resposta.ok) {
            throw Object.assign(new Error(dados.error || 'O servidor não respondeu como esperado. Tente de novo.'),
                { status: resposta.status, dados });
        }
        return dados;
    }

    function recado(texto, { erro = false, botoes = [], fica = false } = {}) {
        const caixa = $('recado');
        clearTimeout(sumir);
        // Sem botão nem erro, o recado sai sozinho para não cobrir a folha.
        if (texto && !erro && !botoes.length && !fica) sumir = setTimeout(() => { caixa.hidden = true; }, 6000);
        caixa.hidden = !texto;
        caixa.className = erro ? 'erro' : '';
        caixa.replaceChildren(texto || '', botoes.length ? el('div', { class: 'botoes' }, ...botoes) : '');
    }

    /** Abre uma janela e devolve o valor do botão escolhido, ou null se ela for fechada. */
    function perguntar(titulo, conteudo, opcoes) {
        return new Promise(resolver => {
            const janela = $('janela');
            const escolher = valor => { janela.close(); resolver(valor); };
            janela.replaceChildren(
                el('h2', {}, titulo), ...[].concat(conteudo),
                el('div', { class: 'acoes' }, ...opcoes.map(([rotulo, valor, classe]) =>
                    botao(rotulo, () => escolher(valor), { class: classe || '' }))));
            // Fechada pela tecla Esc. O aviso de uma janela anterior pode chegar atrasado, com esta já aberta.
            janela.onclose = () => { if (!janela.open) resolver(null); };
            janela.showModal();
        });
    }

    const avisar = (titulo, texto) => perguntar(titulo, el('p', {}, texto), [['Entendi', true, 'principal']]);

    // --- Abas ---------------------------------------------------------------

    function mostrarAba(nome) {
        for (const aba of ['lista', 'editor', 'numeros', 'membros']) $('aba-' + aba).hidden = aba !== nome;
        for (const b of document.querySelectorAll('[data-aba]')) {
            if (b.dataset.aba === nome) b.setAttribute('aria-current', 'page');
            else b.removeAttribute('aria-current');
        }
        history.replaceState(null, '', '#' + nome);
        window.scrollTo(0, 0);
    }

    // --- Rascunho neste aparelho --------------------------------------------

    const linhaVazia = tipo => ({ tipo, valor: null, jogadas: [], resolucao: null });
    const estaVazia = l => l.valor === null && !l.jogadas.length && !l.resolucao;
    const temConteudo = () => !!folha && (folha.jogadores.some(j => j.membro_id || j.final !== null)
        || folha.linhas.some(l => !estaVazia(l)));

    function guardarRascunho() {
        try {
            if (temConteudo()) localStorage.setItem(RASCUNHO, JSON.stringify({ folha, salva }));
            else localStorage.removeItem(RASCUNHO);
        } catch (e) { /* aparelho sem espaço ou modo privado: segue sem rascunho */ }
    }

    function lerRascunho() {
        try {
            const r = JSON.parse(localStorage.getItem(RASCUNHO));
            return r && Array.isArray(r.folha.jogadores) && Array.isArray(r.folha.linhas) ? r : null;
        } catch (e) { return null; }
    }

    const apagarRascunho = () => { try { localStorage.removeItem(RASCUNHO); } catch (e) { /* idem */ } };

    // --- Editor: folha ------------------------------------------------------

    const jogadorVazio = () => ({ membro_id: null, escrito: '', inicial: 0, final: null, caixa_escrita: null });

    function folhaNova(base = {}) {
        return {
            origem: 'digitada', modo: 'placar', data: base.data || '', sede: base.sede || '', mesa: '',
            jogadores: [jogadorVazio(), jogadorVazio(), jogadorVazio()], linhas: [linhaVazia('B')],
        };
    }

    function editar(nova, registro = null) {
        folha = nova;
        salva = registro;
        conferencia = null;
        falha = '';
        if (!folha.linhas.length) folha.linhas.push(linhaVazia('B'));
        folha._continuacao = folha._continuacao || folha.jogadores.some(j => j.inicial);
        for (const l of folha.linhas) l._empate = l._empate || l.jogadas.length > 1;
        desenharEditor();
        conferirLogo(0, false);
    }

    /** Pergunta antes de trocar a folha aberta por outra, se houver algo não salvo. */
    async function podeTrocar() {
        if (!lerRascunho()) return true;
        return await perguntar('Há uma folha não salva',
            el('p', {}, 'Se continuar, o que você digitou nela será perdido.'),
            [['Voltar', null], ['Perder e continuar', true, 'perigo']]);
    }

    // --- Folha de uma partida ao vivo ----------------------------------------

    /** Compara nomes sem ligar para acento, maiúscula ou espaço sobrando, como o servidor. */
    const chave = t => t.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim().split(/\s+/).join(' ');

    /** Quem é o jogador da partida no cadastro: o escolhido ao iniciar ou, se foi digitado, o de mesmo nome ou apelido. */
    function membroDaPartida(nome, id) {
        if (membros.some(m => m.id === id)) return id;
        const iguais = membros.filter(m => chave(m.nome) === chave(nome));
        const achados = iguais.length ? iguais : membros.filter(m => m.apelidos.some(a => chave(a) === chave(nome)));
        return achados.length === 1 ? achados[0].id : null;
    }

    function folhaDaPartida(id, jogo) {
        const [, dia, mes, ano] = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(jogo.date || '') || [];
        const ids = jogo.membro_ids || [];
        return {
            ...folhaNova({ data: ano ? `${ano}-${mes}-${dia}` : '', sede: jogo.venue }),
            origem: 'partida', partida_id: id, mesa: MESAS.includes(jogo.table) ? jogo.table : '',
            jogadores: jogo.player_names.map((nome, i) => ({
                ...jogadorVazio(), membro_id: membroDaPartida(nome, ids[i]), escrito: nome, final: jogo.scores[nome],
            })),
        };
    }

    /** Abre a folha de uma partida ao vivo já preenchida. Só grava quando a pessoa tocar em "Gravar". */
    async function abrirPartida(id) {
        const rascunho = lerRascunho();
        if (rascunho && rascunho.folha.partida_id !== id && !await podeTrocar()) {
            editar(rascunho.folha, rascunho.salva);
            mostrarAba('editor');
            recado('Termine esta folha primeiro. Depois abra a do jogo ao vivo:', {
                botoes: [botao('Abrir a folha do jogo', () => abrirPartida(id))],
            });
            return;
        }
        try {
            const jogo = await api('GET', '/game/' + encodeURIComponent(id));
            if (!jogo.finished) throw new Error('Esta partida ainda não foi finalizada. Volte ao jogo e toque em "Finalizar Jogo".');
            const existente = folhas.find(f => f.partida_id === id && f.situacao !== 'excluida');
            let nova = folhaDaPartida(id, jogo), registro = null, aviso = 'Confira o resultado do jogo ao vivo e toque em "Gravar".';
            if (existente) {
                const r = await api('GET', '/folhas/' + existente.id);
                const mudou = r.folha.jogadores.length !== nova.jogadores.length
                    || r.folha.jogadores.some((j, i) => j.final !== nova.jogadores[i].final);
                if (existente.situacao === 'gravada' && !mudou) {
                    apagarRascunho();
                    mostrarAba('lista');
                    recado('Esta partida já está gravada nas folhas do clube.');
                    return;
                }
                // Data, sede e mesa podem ter sido corrigidas na folha: do jogo vêm os pontos.
                const antes = r.folha.jogadores;
                nova = {
                    ...nova, data: r.folha.data, sede: r.folha.sede, mesa: r.folha.mesa,
                    jogadores: nova.jogadores.map((j, i) => (antes[i] && antes[i].escrito === j.escrito
                        ? { ...j, membro_id: antes[i].membro_id } : j)),
                };
                registro = { id: r.id, revisao: r.revisao, situacao: r.situacao };
                if (mudou) aviso = 'Esta partida já tinha uma folha, e o placar mudou. Coloquei os pontos novos: confira e toque em "Gravar".';
            }
            editar(nova, registro);
            guardarRascunho();
            mostrarAba('editor');
            recado(aviso, { fica: true });
        } catch (e) {
            mostrarAba('lista');
            recado(e.message, { erro: true, botoes: e.status === undefined || e.status === 404 ? [] : [botao('Tentar de novo', () => { recado(''); abrirPartida(id); })] });
        }
    }

    const nomeDoMembro = id => (membros.find(m => m.id === id) || {}).nome;
    const nomeJogador = i => nomeDoMembro(folha.jogadores[i].membro_id) || folha.jogadores[i].escrito || `Jogador ${i + 1}`;

    function desenharEditor() {
        $('titulo-editor').textContent = salva ? (salva.situacao === 'gravada' ? 'Corrigir folha' : 'Folha pendente') : 'Nova folha';
        $('data').value = folha.data;
        $('sede').value = folha.sede;
        $('mesa').value = folha.mesa;
        $('guardar').hidden = !!salva && salva.situacao === 'gravada';
        $('descartar').textContent = salva ? 'Fechar sem salvar' : 'Descartar';
        $('modo').textContent = folha.modo === 'placar' ? 'Digitar também todas as jogadas' : 'Registrar só o placar final';
        grupo('quantos', [[3, '3 jogadores'], [4, '4 jogadores']], folha.jogadores.length, mudarQuantidade);
        $('linha-continuacao').hidden = folha.modo === 'placar';
        $('continuacao').checked = folha._continuacao;
        $('cartao-linhas').hidden = folha.modo === 'placar';
        desenharJogadores();
        desenharLinhas();
        pintar();
    }

    async function trocarModo() {
        const digitadas = folha.linhas.filter(l => !estaVazia(l)).length;
        if (folha.modo === 'jogadas' && digitadas && !await perguntar('Registrar só o placar final?',
            el('p', {}, `${digitadas} jogada(s) já digitada(s) não serão gravadas.`), [['Voltar', null], ['Só o placar', true, 'perigo']])) return;
        folha.modo = folha.modo === 'placar' ? 'jogadas' : 'placar';
        mudouTudo();
    }

    function mudouTudo() {
        desenharEditor();
        conferirLogo();
    }

    function grupo(id, opcoes, atual, aoEscolher) {
        $(id).replaceChildren(...opcoes.map(([valor, rotulo]) =>
            botao(rotulo, () => aoEscolher(valor), { 'aria-pressed': String(valor === atual) })));
    }

    async function mudarQuantidade(n) {
        if (n === folha.jogadores.length) return;
        if (n === 4) {
            folha.jogadores.push(jogadorVazio());
        } else {
            const usadas = folha.linhas.filter(l => l.jogadas.some(j => j.jogador === 3)).length;
            if (usadas && !await perguntar('Tirar o quarto jogador?',
                el('p', {}, `${usadas} jogada(s) dele ficarão sem dono.`), [['Voltar', null], ['Tirar', true, 'perigo']])) return;
            folha.jogadores.pop();
            for (const l of folha.linhas) l.jogadas = l.jogadas.filter(j => j.jogador < 3);
        }
        mudouTudo();
    }

    function desenharJogadores() {
        $('jogadores').replaceChildren(...folha.jogadores.map((jogador, i) => {
            const caixa = el('div', { class: 'jogador' }, el('label', {}, `Jogador ${i + 1}`, seletorDeMembro(jogador)));
            if (jogador.escrito && jogador.escrito !== nomeDoMembro(jogador.membro_id)) {
                caixa.append(el('small', {}, `No jogo ao vivo: ${jogador.escrito}`));
            }
            if (folha.modo === 'placar') {
                caixa.append(el('small', {}, 'Pontos finais'), campoNumero(jogador.final, `Pontos finais do jogador ${i + 1}`, v => {
                    jogador.final = v;
                    conferirLogo();
                }).no);
            } else if (folha._continuacao) {
                caixa.append(el('small', {}, 'Total trazido da folha anterior'), campoNumero(jogador.inicial, `Total trazido do jogador ${i + 1}`, v => {
                    jogador.inicial = v || 0;
                    conferirLogo();
                }).no);
            }
            return caixa;
        }));
    }

    function seletorDeMembro(jogador) {
        const opcao = m => el('option', { value: m.id }, m.situacao === 'visitante' ? `${m.nome} (visitante)` : m.nome);
        const inativos = membros.filter(m => m.situacao === 'inativo');
        const seletor = el('select', {
            onchange: async () => {
                if (seletor.value === NOVO_MEMBRO) {
                    const novo = await criarMembroNaHora(jogador.escrito);
                    if (novo) jogador.membro_id = novo.id;
                } else {
                    jogador.membro_id = seletor.value || null;
                }
                mudouTudo();
            },
        }, el('option', { value: '' }, 'Escolha…'), ...membros.filter(m => m.situacao !== 'inativo').map(opcao));
        if (inativos.length) seletor.append(el('optgroup', { label: 'Inativos' }, ...inativos.map(opcao)));
        seletor.append(el('option', { value: NOVO_MEMBRO }, '+ Novo membro…'));
        seletor.value = jogador.membro_id || '';
        return seletor;
    }

    async function criarMembroNaHora(nome) {
        const campo = el('input', { type: 'text', maxLength: 80, value: nome });
        const visitante = el('input', { type: 'checkbox' });
        const ok = await perguntar('Novo membro', [
            el('label', {}, 'Nome', campo),
            el('label', { class: 'marcar' }, visitante, 'É visitante'),
        ], [['Voltar', null], ['Cadastrar', true, 'principal']]);
        if (!ok) return null;
        try {
            const novo = await api('POST', '/membros', { nome: campo.value, situacao: visitante.checked ? 'visitante' : 'ativo' });
            await carregarMembros();
            return novo;
        } catch (e) {
            await avisar('Não deu para cadastrar', e.message);
            return null;
        }
    }

    // --- Editor: números ----------------------------------------------------

    /** Aceita "72", "+72", "-72" e "−72", com ou sem espaços. */
    function lerNumero(texto) {
        const limpo = texto.replace(/\s/g, '').replace(/[−–]/g, '-');
        if (limpo === '') return { valor: null };
        if (!/^[+-]?\d{1,5}$/.test(limpo)) return { valor: null, invalido: true };
        return { valor: Number(limpo), semSinal: /^\d/.test(limpo) };
    }

    /** Campo de número com botão ±, porque o teclado numérico de alguns celulares não tem o sinal de menos. */
    function campoNumero(valor, rotulo, aoMudar, { ajustar = (v => v), mostrar = numero, aoEnter } = {}) {
        const escrever = v => { campo.value = v === null ? '' : mostrar(v); };
        const ler = () => {
            const lido = lerNumero(campo.value);
            campo.classList.toggle('invalido', !!lido.invalido);
            return lido.semSinal ? ajustar(lido.valor) : lido.valor;
        };
        const campo = el('input', {
            type: 'text', inputMode: 'numeric', autocomplete: 'off', maxLength: 8, 'aria-label': rotulo,
            oninput: () => aoMudar(ler(), lerNumero(campo.value).semSinal),
            onchange: () => { const v = ler(); if (v !== null) escrever(v); },
            onkeydown: e => {
                if (e.key !== 'Enter') return;
                e.preventDefault();
                const v = ler();
                if (v !== null) escrever(v);
                if (aoEnter) aoEnter();
            },
        });
        const sinal = botao('±', () => {
            const v = lerNumero(campo.value).valor;
            if (v === null) {
                campo.value = campo.value.trim() === '−' ? '' : '−';
            } else {
                escrever(-v);
                aoMudar(-v, false);
            }
            campo.focus();
        }, { 'aria-label': `Trocar o sinal: ${rotulo}`, tabIndex: -1 });
        escrever(valor);
        return { no: el('div', { class: 'valor' }, sinal, campo), campo };
    }

    // --- Editor: jogadas ----------------------------------------------------

    const ehDurchmarsch = (valor, tipo) => DURCHMARSCH.includes(naRodadaDeBock(tipo) ? valor / 2 : valor);
    const comSinal = (valor, tipo) => (ehRamsch(tipo) && !ehDurchmarsch(valor, tipo) ? -Math.abs(valor) : Math.abs(valor));

    /** Cada bloco tem uma jogada de Bock ou um Ramsch por jogador. Serve só para sugerir o próximo tipo. */
    function tipoSugerido(ate) {
        const n = folha.jogadores.length;
        let i = ate - 1, contagem = 0;
        if (i < 0) return 'B';
        const bock = naRodadaDeBock(folha.linhas[i].tipo);
        for (; i >= 0 && naRodadaDeBock(folha.linhas[i].tipo) === bock; i--) if (folha.linhas[i].tipo !== 'G') contagem++;
        // Múltiplo, e não só igual, porque pode haver uma segunda rodada seguida de Ramsch.
        const fechou = contagem > 0 && contagem % n === 0;
        return bock === fechou ? 'R' : 'B';
    }

    function desenharLinhas() {
        if (folha.modo === 'placar') return;
        $('linhas').replaceChildren(...folha.linhas.map((l, i) => desenharLinha(l, i)));
    }

    function redesenharLinha(i) {
        $('linhas').children[i].replaceWith(desenharLinha(folha.linhas[i], i));
        pintar();
        conferirLogo();
    }

    function desenharLinha(l, i) {
        const mudou = () => { l.resolucao = null; conferirLogo(); };
        const mudarTipo = tipo => {
            l.tipo = tipo;
            if (l._semSinal && l.valor !== null) l.valor = comSinal(l.valor, tipo);
            if (!ehRamsch(tipo)) { l._empate = false; l.jogadas = l.jogadas.slice(0, 1); }
            l.resolucao = null;
            redesenharLinha(i);
        };

        const escolher = quem => {
            const ja = l.jogadas.find(j => j.jogador === quem);
            if (l._empate) {
                l.jogadas = ja ? l.jogadas.filter(j => j !== ja) : [...l.jogadas, { jogador: quem, total: null }];
                l.jogadas.sort((a, b) => a.jogador - b.jogador);
            } else {
                l.jogadas = ja ? [] : [{ jogador: quem, total: l.jogadas.length ? l.jogadas[0].total : null }];
            }
            l.resolucao = null;
            redesenharLinha(i);
            const nova = $('linhas').children[i];
            (l.jogadas.length && !l._empate ? nova.querySelector('.valor input') : nova.querySelectorAll('.quem button')[quem]).focus();
        };
        const quem = el('div', {
            class: 'grupo quem', role: 'group', 'aria-label': `Quem jogou a linha ${i + 1}`,
            onkeydown: e => {
                const n = Number(e.key) - 1;
                if (n >= 0 && n < folha.jogadores.length) { e.preventDefault(); escolher(n); }
            },
        }, ...folha.jogadores.map((_, j) => botao(nomeJogador(j), () => escolher(j),
            { 'aria-pressed': String(l.jogadas.some(x => x.jogador === j)) })));
        if (naRodadaDeBock(l.tipo)) {
            quem.append(botao('Foi Ramsch', () => mudarTipo(l.tipo === 'BR' ? 'B' : 'BR'), {
                class: 'discreto foi-ramsch', 'aria-pressed': String(l.tipo === 'BR'),
                title: 'Ninguém assumiu o jogo e foi jogado um Ramsch na rodada de Bock',
            }));
        }
        if (ehRamsch(l.tipo)) {
            quem.append(botao('Empate', () => {
                l._empate = !l._empate;
                if (!l._empate) l.jogadas = l.jogadas.slice(0, 1);
                l.resolucao = null;
                redesenharLinha(i);
            }, { class: 'discreto', 'aria-pressed': String(!!l._empate), title: 'Dois ou mais jogadores empataram no Ramsch' }));
        }

        const tipos = el('div', { class: 'grupo tipos', role: 'group', 'aria-label': `Jogo da linha ${i + 1}` },
            ...TIPOS.map(([tipo, rotulo]) => {
                const marcado = l.tipo === tipo || (tipo === 'B' && l.tipo === 'BR');
                return botao(rotulo, () => { if (!marcado) mudarTipo(tipo); }, { 'aria-pressed': String(marcado) });
            }));

        const valor = campoNumero(l.valor, `Valor da linha ${i + 1}`, (v, semSinal) => {
            l.valor = v;
            l._semSinal = !!semSinal;
            mudou();
        }, {
            ajustar: v => comSinal(v, l.tipo),
            mostrar: v => (ehRamsch(l.tipo) && v > 0 ? '+' + v : numero(v)),
            aoEnter: () => irParaLinha(i + 1),
        });

        const totais = el('div', { class: 'totais' }, ...l.jogadas.map(j => {
            const campo = campoNumero(j.total, `Total de ${nomeJogador(j.jogador)} na linha ${i + 1}`,
                v => { j.total = v; mudou(); }, { aoEnter: () => irParaLinha(i + 1) });
            campo.campo.dataset.jogador = j.jogador;
            // No empate há um total por jogador: sem o nome seria fácil trocar um pelo outro.
            return l.jogadas.length > 1 ? el('div', {}, el('small', {}, nomeJogador(j.jogador)), campo.no) : campo.no;
        }));

        const no = el('div', { class: 'linha', onfocusout: () => setTimeout(pintar) },
            el('span', { class: 'numero' }, String(i + 1)), quem, tipos, valor.no, totais,
            el('div', { class: 'botoes lado' },
                botao('+', () => inserirLinha(i), { title: 'Inserir jogada antes desta', 'aria-label': `Inserir jogada antes da linha ${i + 1}` }),
                botao('×', () => removerLinha(i), { title: 'Remover jogada', 'aria-label': `Remover a linha ${i + 1}` })));
        return no;
    }

    function inserirLinha(i) {
        folha.linhas.splice(i, 0, linhaVazia(tipoSugerido(i)));
        desenharLinhas();
        irParaLinha(i);
        pintar();
        conferirLogo();
    }

    function removerLinha(i) {
        const [removida] = folha.linhas.splice(i, 1);
        if (!folha.linhas.length) folha.linhas.push(linhaVazia('B'));
        desenharLinhas();
        conferirLogo();
        if (estaVazia(removida)) return;
        const dona = folha;
        recado(`Linha ${i + 1} removida.`, {
            botoes: [botao('Desfazer', () => {
                recado('');
                if (folha !== dona) return;
                folha.linhas.splice(i, 0, removida);
                desenharLinhas();
                conferirLogo();
            })],
        });
    }

    function irParaLinha(i) {
        if (i === folha.linhas.length) {
            folha.linhas.push(linhaVazia(tipoSugerido(i)));
            $('linhas').append(desenharLinha(folha.linhas[i], i));
        }
        const no = $('linhas').children[i];
        (folha.linhas[i].jogadas.length ? no.querySelector('.valor input') : no.querySelector('.quem button')).focus();
        no.scrollIntoView({ block: 'center' });
    }

    // --- Editor: conferência ------------------------------------------------

    function folhaParaEnviar() {
        const linhas = [...folha.linhas];
        while (linhas.length && estaVazia(linhas[linhas.length - 1])) linhas.pop();
        return { ...folha, linhas };
    }

    /** `alterou` é falso quando a folha só foi aberta: abrir sem mexer não deixa rascunho. */
    function conferirLogo(demora = 250, alterou = true) {
        if (alterou) {
            guardarRascunho();
            recado('');
        }
        $('gravar').disabled = true;
        clearTimeout(espera);
        espera = setTimeout(async () => {
            const este = ++pedido;
            try {
                const r = await api('POST', '/folhas/conferir', { folha: folhaParaEnviar() });
                if (este !== pedido) return;
                conferencia = r;
                falha = '';
            } catch (e) {
                if (este !== pedido) return;
                conferencia = null;
                falha = e.message;
            }
            pintar();
        }, demora);
    }

    function pintar() {
        if (!folha) return;
        const c = conferencia;
        [...$('linhas').children].forEach((no, i) => pintarLinha(no, folha.linhas[i], c && c.linhas[i]));

        $('placar').replaceChildren(...(c ? c.placar.map(p => el('div', {},
            nomeJogador(p.jogador) + ' ', el('strong', { class: cor(p.pontos) }, numero(p.pontos)),
            el('small', {}, p.caixa ? ` paga ${reais(p.caixa)}` : p.colocacao === 1 && c.caixa_total ? ' 1º' : ''))) : []),
            c && c.caixa_total ? el('div', {}, el('small', {}, `Caixa ${reais(c.caixa_total)}`)) : '');

        const faltas = $('faltas');
        if (!c) {
            faltas.replaceChildren(...(falha ? [falha + ' O que você digitou está guardado neste aparelho. ',
                botao('Conferir de novo', () => conferirLogo(0, false))] : []));
            $('gravar').disabled = true;
            return;
        }
        const linhas = c.linhas.map((l, i) => (l.avisos.some(a => a.bloqueia) ? i : -1)).filter(i => i >= 0);
        const texto = a => (a.jogador === null ? a.texto : `${nomeJogador(a.jogador)}: ${a.texto}`);
        const falta = new Set(c.avisos.filter(a => a.codigo.startsWith('sem_'))
            .map(a => a.texto.replace(/^Faltam? /, '').replace(/\.$/, '')));
        faltas.replaceChildren(
            falta.size ? el('div', {}, `Falta: ${[...falta].join(', ')}.`) : '',
            ...c.avisos.filter(a => a.bloqueia && !a.codigo.startsWith('sem_')).map(a => el('div', {}, texto(a))),
            linhas.length ? botao(linhas.length === 1 ? `Resolver a linha ${linhas[0] + 1}` : `Resolver ${linhas.length} linhas, a começar pela ${linhas[0] + 1}`,
                () => $('linhas').children[linhas[0]].scrollIntoView({ block: 'center', behavior: 'smooth' })) : '',
            ...c.avisos.filter(a => !a.bloqueia).map(a => el('div', { class: 'so-informa' }, texto(a))));
        $('gravar').disabled = gravando || c.pendencias > 0;
    }

    function pintarLinha(no, l, c) {
        no.querySelectorAll('.aviso').forEach(a => a.remove());
        no.classList.remove('pendente');
        // O botão só aparece quando pode fazer sentido, e some se o aviso da linha já faz a mesma pergunta.
        const foiRamsch = no.querySelector('.foi-ramsch');
        if (foiRamsch) {
            foiRamsch.hidden = l.tipo === 'B' && (!(l.valor < 0 || ehDurchmarsch(l.valor, 'B'))
                || !!(c && c.avisos.some(a => a.codigo === 'ramsch_em_bock')));
        }
        if (!c) return;
        no.querySelectorAll('[data-jogador]').forEach(campo => {
            campo.placeholder = l.valor === null ? '' : numero(c.totais[campo.dataset.jogador]);
        });
        const digitando = no.contains(document.activeElement);
        for (const a of c.avisos) {
            if (digitando && (a.codigo === 'sem_dono' || a.codigo === 'sem_valor')) continue;
            const aviso = el('div', { class: a.bloqueia ? 'aviso bloqueia' : 'aviso' }, ...textoDoAviso(l, a));
            no.append(aviso);
            if (a.bloqueia) no.classList.add('pendente');
        }
    }

    function textoDoAviso(l, a) {
        const resolver = (rotulo, muda) => botao(rotulo, () => {
            muda();
            redesenharLinha(folha.linhas.indexOf(l));
        });
        const aceitar = rotulo => resolver(rotulo, () => { l.resolucao = 'aceito'; });
        const desfazer = resolver('Desfazer', () => { l.resolucao = null; });
        const dequem = l.jogadas.length > 1 && a.jogador !== null ? nomeJogador(a.jogador) + ': ' : '';

        if (a.codigo === 'soma') {
            const jogada = l.jogadas.find(j => j.jogador === a.jogador);
            const escrito = numero(jogada.total), certo = numero(a.sugestao);
            if (l.resolucao === 'refeito') return [`${dequem}Vale ${certo}. No papel está ${escrito}.`, desfazer];
            if (l.resolucao === 'aceito') return [`${dequem}Mantido o total do papel, ${escrito}. A conta dá ${certo}.`, desfazer];
            return [dequem + a.texto, resolver(`Usar ${certo}`, () => { l.resolucao = 'refeito'; }), aceitar(`Manter ${escrito}`)];
        }
        if (a.codigo === 'ramsch_em_bock') return [a.texto, resolver('Foi Ramsch', () => { l.tipo = 'BR'; })];
        if (a.codigo === 'sem_dono') {
            return a.bloqueia ? [a.texto, aceitar('Gravar sem dono')] : ['Gravado sem dono: não soma para ninguém.', desfazer];
        }
        if (a.codigo === 'sem_valor') {
            if (!a.bloqueia) return ['Gravado sem o valor do jogo.', desfazer];
            return [a.texto, a.sugestao !== null && resolver(`Usar ${numero(a.sugestao)}`, () => { l.valor = a.sugestao; }),
                aceitar('Gravar sem valor')].filter(Boolean);
        }
        return [a.texto];
    }

    // --- Gravar -------------------------------------------------------------

    const resumoDaFolha = f => `${dataCurta(f.data)}, ${f.mesa || 'sem mesa'}, ${f.sede || 'sem sede'}: `
        + f.placar.map(p => `${p.nome || '?'} ${numero(p.pontos)}`).join(', ');

    async function salvar(situacao, confirmar_repetida = false) {
        if (gravando) return;
        gravando = true;
        $('gravar').disabled = $('guardar').disabled = true;
        try {
            const corpo = { folha: folhaParaEnviar(), situacao, confirmar_repetida, revisao: salva ? salva.revisao : undefined };
            await (salva ? api('PUT', '/folhas/' + salva.id, corpo) : api('POST', '/folhas', corpo));
            const base = { data: folha.data, sede: folha.sede };
            apagarRascunho();
            folha = salva = conferencia = null;
            clearTimeout(espera);
            pedido++;
            mostrarAba('lista');
            await carregarFolhas();
            recado(situacao === 'gravada' ? 'Folha gravada.' : 'Folha guardada nas pendentes.', {
                botoes: [botao('Registrar outra mesa desta noite', () => { recado(''); editar(folhaNova(base)); mostrarAba('editor'); })],
            });
        } catch (e) {
            if (e.status === 409 && e.dados.repetidas) {
                const sim = await perguntar('Esta partida já foi gravada?', [
                    el('p', {}, 'Encontrei uma folha com a mesma mesa da noite ou o mesmo placar:'),
                    ...e.dados.repetidas.map(f => el('p', {}, resumoDaFolha(f))),
                ], [['Voltar', null], ['Gravar mesmo assim', true, 'principal']]);
                gravando = false;
                if (sim) return salvar(situacao, true);
            } else {
                await avisar('Não deu para salvar', e.message + ' O que você digitou continua aqui.');
            }
        } finally {
            gravando = false;
            $('guardar').disabled = false;
            if (folha) pintar();
        }
    }

    // --- Lista de folhas ----------------------------------------------------

    async function carregarFolhas() {
        const secao = $('aba-lista');
        try {
            folhas = await api('GET', '/folhas');
        } catch (e) {
            secao.replaceChildren(el('div', { class: 'cartao' }, el('p', {}, e.message), botao('Tentar de novo', carregarFolhas)));
            return;
        }
        const sedes = new Map(folhas.filter(f => f.sede).map(f => [f.sede.toLocaleLowerCase('pt-BR'), f.sede]));
        $('sedes').replaceChildren(...[...sedes.values()].map(s => el('option', { value: s })));

        const parte = (situacao, titulo) => {
            const itens = folhas.filter(f => f.situacao === situacao);
            return itens.length ? [el('h3', {}, `${titulo} (${itens.length})`), ...itens.map(cartaoDaFolha)] : [];
        };
        const excluidas = folhas.filter(f => f.situacao === 'excluida');
        secao.replaceChildren(
            ...(folhas.length ? [] : [el('div', { class: 'cartao' },
                el('p', {}, 'Nenhuma folha registrada ainda.'), botao('Registrar a primeira', () => abrirNova(), { class: 'principal' }))]),
            ...parte('pendente', 'Pendentes'), ...parte('gravada', 'Gravadas'),
            excluidas.length ? el('details', { class: 'cartao' }, el('summary', {}, `Excluídas (${excluidas.length})`),
                ...excluidas.map(cartaoDaFolha)) : '');
    }

    /** "Ana 144 · Bruno 2 · Célia −151", com quem venceu em negrito. */
    const nomesEPontos = placar => placar.flatMap((p, i) => [i ? ' · ' : '',
        el(p.colocacao === 1 ? 'strong' : 'span', {}, p.nome || '?'), ' ', el('span', { class: cor(p.pontos) }, numero(p.pontos))]);

    function cartaoDaFolha(f) {
        const excluida = f.situacao === 'excluida';
        return el('div', { class: 'cartao item' },
            el('div', {},
                el('p', {}, el('strong', {}, dataCurta(f.data)), ` · ${f.mesa || 'sem mesa'} · ${f.sede || 'sem sede'}`),
                el('p', {}, ...nomesEPontos(f.placar)),
                f.partida_id && el('p', { class: 'apagado' }, 'Veio do jogo ao vivo.'),
                f.inicio_nao_registrado && el('p', { class: 'apagado' }, 'Continuação: o início não foi registrado.'),
                f.tem_jogadas && el('p', { class: 'apagado' }, 'Com todas as jogadas.'),
                ...f.ressalvas.map(r => el('p', { class: 'apagado' }, el('span', { class: 'selo' }, 'Ressalva'), r))),
            el('div', { class: 'botoes' },
                excluida ? botao('Restaurar', () => restaurar(f)) : botao('Abrir', () => abrir(f)),
                !excluida && botao('Excluir', () => excluir(f), { class: 'discreto' })));
    }

    async function abrirNova() {
        const r = lerRascunho();
        if (folha && !salva) { mostrarAba('editor'); return; }
        if (r && !await podeTrocar()) { mostrarAba('editor'); return; }
        apagarRascunho();
        editar(folhaNova());
        mostrarAba('editor');
    }

    async function abrir(f) {
        if (!await podeTrocar()) return;
        try {
            const r = await api('GET', '/folhas/' + f.id);
            recado('');
            apagarRascunho();
            editar(r.folha, { id: r.id, revisao: r.revisao, situacao: r.situacao });
            mostrarAba('editor');
        } catch (e) { avisar('Não deu para abrir', e.message); }
    }

    async function excluir(f) {
        if (!await perguntar('Excluir esta folha?', [el('p', {}, resumoDaFolha(f)),
            el('p', { class: 'apagado' }, 'Ela sai do ranking, mas fica em "Excluídas" e pode ser restaurada.')],
            [['Voltar', null], ['Excluir', true, 'perigo']])) return;
        try {
            await api('POST', `/folhas/${f.id}/excluir`);
            await carregarFolhas();
            recado('Folha excluída.', { botoes: [botao('Desfazer', () => { recado(''); restaurar(f); })] });
        } catch (e) { avisar('Não deu para excluir', e.message); }
    }

    async function restaurar(f, confirmar_repetida = false) {
        try {
            await api('POST', `/folhas/${f.id}/restaurar`, { confirmar_repetida });
            await carregarFolhas();
            recado('Folha restaurada.');
        } catch (e) {
            if (e.status === 409 && e.dados.repetidas) {
                if (await perguntar('Já existe uma igual', [el('p', {}, 'Esta folha parece repetir uma já gravada:'),
                    ...e.dados.repetidas.map(r => el('p', {}, resumoDaFolha(r)))],
                    [['Voltar', null], ['Restaurar mesmo assim', true, 'principal']])) return restaurar(f, true);
            } else avisar('Não deu para restaurar', e.message);
        }
    }

    // --- Números ------------------------------------------------------------

    const media = v => (v < 0 ? '−' : '') + Math.abs(v).toFixed(1).replace('.', ',');
    const quantas = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;

    async function carregarNumeros(ano = '') {
        const secao = $('aba-numeros');
        let r;
        try {
            r = await api('GET', '/numeros' + (ano ? '?ano=' + ano : ''));
        } catch (e) {
            secao.replaceChildren(el('div', { class: 'cartao' }, el('p', {}, e.message), botao('Tentar de novo', () => carregarNumeros(ano))));
            return;
        }
        if (!r.ano) {
            secao.replaceChildren(el('div', { class: 'cartao' },
                el('p', {}, 'Os números aparecem aqui depois que a primeira folha for gravada.')));
            return;
        }
        const mesas = r.noites.reduce((soma, n) => soma + n.mesas.length, 0);
        secao.replaceChildren(
            el('h2', {}, `Números de ${r.ano}`),
            r.anos.length > 1 ? el('div', { class: 'grupo anos', role: 'group', 'aria-label': 'Ano' },
                ...r.anos.map(a => botao(a, () => carregarNumeros(a), { 'aria-pressed': String(a === r.ano) }))) : '',
            el('div', { class: 'cartao' },
                el('p', {}, `${quantas(r.noites.length, 'noite', 'noites')} e ${quantas(mesas, 'mesa', 'mesas')}.`),
                el('table', { class: 'numeros' },
                    el('thead', {}, el('tr', {}, ...['Jogador', 'Noites', 'Mesas', 'Vitórias', 'Média'].map(t => el('th', { scope: 'col' }, t)))),
                    el('tbody', {}, ...r.jogadores.map(j => el('tr', {},
                        el('th', { scope: 'row' }, j.nome), ...[j.noites, j.mesas, j.vitorias].map(v => el('td', {}, String(v))),
                        el('td', { class: cor(j.media) }, media(j.media)))))),
                el('p', { class: 'apagado' }, 'Vitórias: mesas em que terminou em primeiro; no empate, conta para os dois. '
                    + 'Média: pontos finais por mesa. Isto ainda não é o ranking.')),
            el('h3', {}, 'Noites'),
            ...r.noites.map(n => el('div', { class: 'cartao noite' },
                el('p', {}, el('strong', {}, dataCurta(n.data)), ` · ${n.sedes.join(' e ')}`),
                ...n.mesas.map(m => el('p', {}, el('span', { class: 'apagado' }, m.mesa + ': '), ...nomesEPontos(m.placar))))));
    }

    // --- Membros ------------------------------------------------------------

    async function carregarMembros() {
        membros = await api('GET', '/membros');
        desenharMembros();
    }

    function formularioDeMembro(membro, aoTerminar) {
        const nome = el('input', { type: 'text', value: membro ? membro.nome : '', maxLength: 80, required: true });
        const apelidos = el('input', { type: 'text', value: membro ? membro.apelidos.join(', ') : '', placeholder: 'Ex.: Bru, B' });
        const situacao = el('select', {}, ...Object.entries(SITUACOES).map(([v, r]) => el('option', { value: v }, r)));
        situacao.value = membro ? membro.situacao : 'ativo';
        return el('form', {
            class: 'cartao', onsubmit: async e => {
                e.preventDefault();
                const corpo = { nome: nome.value, apelidos: apelidos.value.split(','), situacao: situacao.value };
                try {
                    await (membro ? api('PUT', '/membros/' + membro.id, corpo) : api('POST', '/membros', corpo));
                    await carregarMembros();
                    recado(membro ? 'Membro atualizado.' : `${corpo.nome.trim()} entrou no cadastro.`);
                    if (folha) { desenharJogadores(); desenharLinhas(); pintar(); }
                } catch (erro) { avisar('Não deu para salvar', erro.message); }
            },
        },
            el('div', { class: 'campos' },
                el('label', {}, 'Nome', nome),
                el('label', {}, 'Apelidos, separados por vírgula', apelidos),
                el('label', {}, 'Situação', situacao)),
            el('div', { class: 'acoes' }, membro && botao('Voltar', aoTerminar),
                el('button', { type: 'submit', class: 'principal' }, membro ? 'Salvar' : 'Cadastrar')));
    }

    function desenharMembros() {
        $('aba-membros').replaceChildren(
            el('h2', {}, 'Novo membro'), formularioDeMembro(null),
            el('h2', {}, `Cadastro (${membros.length})`),
            ...membros.map(m => {
                const item = el('div', { class: 'cartao item' },
                    el('div', {},
                        el('p', {}, el('strong', {}, m.nome), m.situacao !== 'ativo' ? ` · ${SITUACOES[m.situacao]}` : ''),
                        m.apelidos.length ? el('p', { class: 'apagado' }, 'Também aparece como: ' + m.apelidos.join(', ')) : ''),
                    botao('Editar', () => item.replaceWith(formularioDeMembro(m, desenharMembros)), { 'aria-label': `Editar ${m.nome}` }));
                return item;
            }));
    }

    // --- Início -------------------------------------------------------------

    $('mesa').append(el('option', { value: '' }, 'Escolha…'), ...MESAS.map(m => el('option', { value: m }, m)));
    for (const campo of ['data', 'sede', 'mesa']) {
        $(campo).addEventListener('input', () => { folha[campo] = $(campo).value; conferirLogo(); });
    }
    $('continuacao').addEventListener('change', () => {
        folha._continuacao = $('continuacao').checked;
        if (!folha._continuacao) for (const j of folha.jogadores) j.inicial = 0;
        mudouTudo();
    });
    $('modo').addEventListener('click', trocarModo);
    $('nova-linha').addEventListener('click', () => { irParaLinha(folha.linhas.length); pintar(); });
    $('gravar').addEventListener('click', () => salvar('gravada'));
    $('guardar').addEventListener('click', () => salvar('pendente'));
    $('descartar').addEventListener('click', async () => {
        if (!await podeTrocar()) return;
        apagarRascunho();
        folha = salva = conferencia = null;
        clearTimeout(espera);
        pedido++;
        mostrarAba('lista');
    });
    document.querySelectorAll('[data-aba]').forEach(b => b.addEventListener('click', () => {
        recado('');
        if (b.dataset.aba === 'editor') { abrirNova(); return; }
        mostrarAba(b.dataset.aba);
        if (b.dataset.aba === 'lista') carregarFolhas();
        if (b.dataset.aba === 'numeros') carregarNumeros();
    }));

    (async function iniciar() {
        const partida = new URLSearchParams(location.search).get('partida');
        if (partida) history.replaceState(null, '', location.pathname);  // recarregar depois não reabre a mesma partida
        const inicial = location.hash === '#membros' || location.hash === '#numeros' ? location.hash.slice(1) : 'lista';
        mostrarAba(inicial);
        try {
            await carregarMembros();
        } catch (e) {
            recado(e.message, { erro: true, botoes: [botao('Tentar de novo', () => location.reload())] });
            return;
        }
        await carregarFolhas();
        if (inicial === 'numeros') carregarNumeros();
        if (partida) { await abrirPartida(partida); return; }
        const r = lerRascunho();
        if (r) {
            editar(r.folha, r.salva);
            mostrarAba('editor');
            recado('Recuperei a folha que você estava digitando neste aparelho.');
        }
    })();
})();
