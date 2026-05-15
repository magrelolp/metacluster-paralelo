/*
 * QuizPlay: anima clusters reais em velocidade natural, pausa em momentos
 * chave e faz perguntas de multipla escolha. Feedback com estrelinhas
 * (acerto) ou joinha pra baixo (erro) + explicacao.
 *
 * Suporta fullscreen: usa <div class="fancy-popup"> com position:fixed pra
 * ficar sempre visivel.
 *
 * Multi-quiz: se lesson.questions for vazio mas lesson.quiz_types existir,
 * agrega perguntas de varios quizzes (carregados via data_ref shared).
 */
(function() {
    'use strict';

    const QuizPlay = {
        lesson: null,
        lessonId: null,
        questions: [],     // lista final de perguntas (pode vir de varios quizzes)
        quizSources: [],   // [{type, title, questions}] pra mostrar progresso
        currentIdx: 0,
        currentCluster: -1,
        maxCluster: 0,
        allClusters: [],
        isPlaying: false,
        _playTimer: null,
        _speedMs: 700,     // velocidade base (ms por cluster)
        _stats: { correct: 0, wrong: 0, total: 0 },

        async init(lesson, lessonId) {
            this.lesson = lesson;
            this.lessonId = lessonId;
            // Esconde painel de forming-related (nao usado aqui)
            const pb = document.querySelector('.player-bar');
            if (pb) pb.style.display = 'none';
            // Carrega o(s) quiz(es)
            await this._resolveQuestions();
            if (!this.questions.length) {
                this._renderError(
                    'Nenhuma pergunta disponivel nesse quiz.');
                return;
            }
            // Pega clusters do primeiro dataset/variant pedido nas questions
            // (simplificacao: todas as questions do quiz usam o MESMO dataset
            //  e variant. Pra multi-quiz de tipos diferentes, uso o dataset
            //  do primeiro quiz).
            const q0 = this.questions[0];
            const shared = lesson._shared || lesson;  // data_ref ja resolvido
            const datasets = shared.datasets || [];
            const dsIdx = q0._dataset_idx != null ? q0._dataset_idx : 0;
            const ds = datasets[dsIdx] || datasets[0] || {};
            const variants = (ds && ds.variants) || [];
            // Procura variant por step/delta; senao pega a 0.150/1500; senao a 0
            let variant = variants.find(v => Math.abs(v.step - 0.150) < 0.0001
                                             && v.delta === 1500);
            if (!variant) variant = variants[0];
            if (!variant) {
                this._renderError(
                    'Nenhum dataset de clusters disponivel pra esse quiz.');
                return;
            }
            this.allClusters = variant.clusters || [];
            this.maxCluster = this.allClusters.length;
            // Inject step pro viewer renderer
            this.lesson.price_step = variant.step;
            // Prepara o Viewer em modo playback (nao exerciseMode, nao
            // formationMode) — ele desenha clusters normais.
            this.lesson.clusters = [];
            this.lesson.mode = 'quiz_play';
            Viewer.init(this.lesson);
            // Pre-computa o price range usando TODOS os clusters do dia,
            // assim a escala vertical fica FIXA desde o inicio e nao muda
            // conforme a animacao adiciona clusters novos. Permite o aluno
            // manter seu zoom/pan durante o quiz todo.
            this._lockViewerRange();
            // Hide markers (aluno nao deve ter dicas visuais)
            Viewer.exerciseMarkerFilter = [
                'EC', 'AC', 'EV', 'AV', 'PC', 'RC', 'PV', 'RV',
                'P.C', 'R.C', 'P.V', 'R.V', 'EX.TOPO', 'EX.FUNDO',
            ];
            this._buildUI();
            requestAnimationFrame(() => {
                Viewer.resize();
                // Aplica preset de zoom salvo (se houver)
                this._loadZoomPreset();
                this._updateStatus();
            });
        },

        _loadZoomPreset() {
            try {
                const raw = localStorage.getItem(
                    'fac_trader_quiz_zoom_preset_v1');
                if (!raw) return;
                const p = JSON.parse(raw);
                if (p.zoomY != null) Viewer.zoomY = p.zoomY;
                if (p.zoomX != null) Viewer.zoomX = p.zoomX;
                if (p.viewCount != null) Viewer.viewCount = p.viewCount;
                if (p.panY != null) Viewer.panY = p.panY;
                if (typeof p.anchorH === 'boolean') {
                    Viewer.toggleAnchorH(p.anchorH);
                }
                if (typeof p.anchorV === 'boolean') {
                    Viewer.toggleAnchorV(p.anchorV);
                }
                Viewer.draw();
            } catch {}
        },

        _saveZoomPreset() {
            try {
                const p = {
                    zoomY: Viewer.zoomY,
                    zoomX: Viewer.zoomX,
                    viewCount: Viewer.viewCount,
                    panY: Viewer.panY,
                    anchorH: Viewer.anchorH,
                    anchorV: Viewer.anchorV,
                };
                localStorage.setItem(
                    'fac_trader_quiz_zoom_preset_v1', JSON.stringify(p));
            } catch {}
        },

        // Sorteia n_questions itens do pool com espacamento minimo entre
        // at_cluster. Garante que perguntas fiquem distantes (nao cluster
        // logo depois de outro) e que cada execucao use clusters
        // diferentes (shuffle Fisher-Yates).
        _sampleFromPool(pool, n, minSpacing) {
            if (!pool || pool.length === 0) return [];
            const copy = pool.slice();
            // Fisher-Yates shuffle
            for (let i = copy.length - 1; i > 0; i--) {
                const j = Math.floor(Math.random() * (i + 1));
                [copy[i], copy[j]] = [copy[j], copy[i]];
            }
            const picked = [];
            for (const q of copy) {
                if (picked.length >= n) break;
                const at = q.at_cluster || 0;
                // Rejeita se muito perto de qualquer ja escolhido
                if (picked.some(p =>
                    Math.abs((p.at_cluster || 0) - at) < minSpacing)) continue;
                picked.push(q);
            }
            // Se nao conseguiu N com o espacamento, relaxa gradativamente
            if (picked.length < n) {
                for (const q of copy) {
                    if (picked.length >= n) break;
                    if (picked.indexOf(q) >= 0) continue;
                    const at = q.at_cluster || 0;
                    if (picked.some(p =>
                        Math.abs((p.at_cluster || 0) - at)
                        < Math.max(10, minSpacing / 3))) continue;
                    picked.push(q);
                }
            }
            // Ordena por at_cluster pra animacao fazer sentido
            picked.sort((a, b) => (a.at_cluster || 0) - (b.at_cluster || 0));
            return picked;
        },

        _extractQuestionsFromQuiz(quiz) {
            // Preferencia pool + sample; fallback no 'questions' antigo
            if (Array.isArray(quiz.questions_pool)
                && quiz.questions_pool.length > 0) {
                const n = quiz.questions_per_run || 3;
                const spacing = quiz.min_spacing || 60;
                return this._sampleFromPool(quiz.questions_pool, n, spacing);
            }
            return Array.isArray(quiz.questions) ? quiz.questions : [];
        },

        async _resolveQuestions() {
            const params = new URLSearchParams(window.location.search);
            const types = (params.get('types') || '').split(',')
                .map(s => s.trim()).filter(Boolean);
            if (types.length > 0) {
                // Modo multi-quiz: carrega cada quiz_{type}.json e mescla
                const loaded = await Promise.all(types.map(async t => {
                    try {
                        const r = await fetch(
                            `/data/aulas/quiz_${t}.json`,
                            { cache: 'no-store' });
                        if (!r.ok) return null;
                        return await r.json();
                    } catch { return null; }
                }));
                const all = [];
                for (const q of loaded) {
                    if (!q) continue;
                    const picked = this._extractQuestionsFromQuiz(q);
                    if (!picked.length) continue;
                    const dsIdx = q.dataset_idx != null ? q.dataset_idx : 0;
                    for (const item of picked) {
                        all.push(Object.assign({}, item, {
                            _quiz_title: q.title,
                            _quiz_type: q.quiz_type,
                            _dataset_idx: dsIdx,
                        }));
                    }
                    this.quizSources.push({
                        type: q.quiz_type,
                        title: q.title,
                        count: picked.length,
                    });
                }
                // Ordena por at_cluster pra fazer sentido na animacao
                all.sort((a, b) => (a.at_cluster || 0) - (b.at_cluster || 0));
                // Remove perguntas consecutivas com at_cluster muito proximo
                // (de quizzes diferentes que sortearam ocorrencias perto)
                const MIN_CROSS_SPACING = 40;
                const filtered = [];
                for (const q of all) {
                    const at = q.at_cluster || 0;
                    if (filtered.length > 0) {
                        const last = filtered[filtered.length - 1];
                        if (at - (last.at_cluster || 0) < MIN_CROSS_SPACING) {
                            continue;
                        }
                    }
                    filtered.push(q);
                }
                this.questions = filtered;
            } else {
                // Quiz unico
                const picked = this._extractQuestionsFromQuiz(this.lesson);
                const dsIdx = this.lesson.dataset_idx != null
                    ? this.lesson.dataset_idx : 0;
                this.questions = picked.map(q => Object.assign({}, q, {
                    _quiz_title: this.lesson.title,
                    _quiz_type: this.lesson.quiz_type,
                    _dataset_idx: dsIdx,
                }));
                if (this.lesson.title) {
                    this.quizSources.push({
                        type: this.lesson.quiz_type,
                        title: this.lesson.title,
                        count: this.questions.length,
                    });
                }
            }
            this._stats.total = this.questions.length;
        },

        _buildUI() {
            const area = document.getElementById('narration-area');
            if (!area) return;
            const ns = document.getElementById('no-selection');
            if (ns) ns.style.display = 'none';
            const cd = document.getElementById('cluster-details');
            if (cd) cd.style.display = 'none';
            const sources = this.quizSources.map(s =>
                `<li>${this._esc(s.title)} <span class="q-count">(${s.count})</span></li>`
            ).join('');
            area.innerHTML = `
                <div class="quiz-panel">
                    <div class="q-intro">
                        <h2>Quiz</h2>
                        ${this.lesson.intro ? `<p class="q-intro-text">${this._esc(this.lesson.intro)}</p>` : ''}
                        <ul class="q-sources-list">${sources}</ul>
                        <div class="q-stats-strip">
                            <span>Perguntas: <b id="q-total">${this._stats.total}</b></span>
                            <span class="q-sep">|</span>
                            <span>Acertos: <b id="q-correct" class="q-ok">0</b></span>
                            <span class="q-sep">|</span>
                            <span>Erros: <b id="q-wrong" class="q-err">0</b></span>
                        </div>
                    </div>
                    <div class="q-controls">
                        <button class="q-btn q-btn-primary" id="q-play-pause">
                            <span id="q-play-icon">&#9654;</span>
                            <span id="q-play-text">Iniciar Quiz</span>
                        </button>
                        <div class="q-speed">
                            Velocidade:
                            <button data-ms="1400">Lento</button>
                            <button data-ms="700" class="active">Normal</button>
                            <button data-ms="300">Rapido</button>
                        </div>
                    </div>
                    <div class="q-status" id="q-status">Clique Iniciar Quiz pra comecar.</div>
                </div>
            `;
            document.getElementById('q-play-pause')
                .addEventListener('click', () => this._togglePlay());
            document.querySelectorAll('.q-speed button').forEach(b => {
                b.addEventListener('click', () => {
                    document.querySelectorAll('.q-speed button')
                        .forEach(x => x.classList.remove('active'));
                    b.classList.add('active');
                    this._speedMs = parseInt(b.dataset.ms, 10);
                });
            });
        },

        _togglePlay() {
            if (this.isPlaying) {
                this._pause();
                return;
            }
            // Primeiro play: pergunta se quer ajustar zoom antes
            if (this.currentCluster < 0 && !this._zoomPrompted) {
                this._askZoomAdjust();
                return;
            }
            this._play();
        },

        _askZoomAdjust() {
            this._zoomPrompted = true;
            FancyPopup.show({
                kind: 'question',
                placement: 'side',
                title: 'Ajustar zoom antes do quiz?',
                bodyHTML: `
                    <p>Voce pode ajustar o zoom/pan dos clusters antes do
                    quiz comecar. Use roda do mouse (zoom vertical), Shift +
                    roda (largura dos clusters), arrastar pra mover, e os
                    botoes de <b>ancora H/V</b> no canto superior direito do
                    grafico pra travar o seguimento do cluster atual.</p>
                    <p class="f-why">Seu ajuste sera <b>salvo como preset</b>
                    pra ser aplicado automaticamente nos proximos quizzes.</p>
                    <div style="display:flex;gap:8px;margin-top:12px;">
                        <button class="fp-ok" id="qzoom-adjust"
                            style="flex:1;">Ajustar primeiro</button>
                        <button class="fp-ok" id="qzoom-skip"
                            style="flex:1;background:#555;">Iniciar agora</button>
                    </div>
                `,
                closable: false,
            });
            setTimeout(() => {
                const adj = document.getElementById('qzoom-adjust');
                const skp = document.getElementById('qzoom-skip');
                if (adj) adj.addEventListener('click', () => {
                    FancyPopup.hide();
                    this._enterAdjustMode();
                });
                if (skp) skp.addEventListener('click', () => {
                    FancyPopup.hide();
                    this._saveZoomPreset();
                    this._play();
                });
            }, 0);
        },

        _enterAdjustMode() {
            // Mostra 1 cluster de amostra (do meio do dia) pra user ajustar
            const sampleIdx = Math.floor(this.maxCluster / 2);
            this.lesson.clusters = this.allClusters.slice(0, sampleIdx + 1);
            Viewer.lesson.clusters = this.lesson.clusters;
            Viewer.currentIdx = sampleIdx;
            Viewer.viewStart = Math.max(
                0, sampleIdx - (Viewer.viewCount || 22) + 5);
            Viewer.draw();
            // Muda o botao Play pra "Iniciar Quiz"
            const txt = document.getElementById('q-play-text');
            const icon = document.getElementById('q-play-icon');
            if (txt) txt.textContent = 'Iniciar Quiz agora';
            if (icon) icon.innerHTML = '&#9654;';
            // Substitui o handler: proximo click comeca de verdade
            this._adjustMode = true;
            const st = document.getElementById('q-status');
            if (st) st.innerHTML = '<b style="color:#ffcc66;">'
                + 'Ajuste o zoom/pan/ancoras agora e clique em '
                + '"Iniciar Quiz agora" quando terminar.</b>';
        },

        _skipPassedQuestions() {
            // Remove perguntas cujo at_cluster ja foi ultrapassado pelo
            // currentCluster (edge case comum em multi-quiz, quando uma
            // revelacao anterior avanca alem do at_cluster da proxima).
            let nextQ = this.questions[this.currentIdx];
            while (nextQ && this.currentCluster > (nextQ.at_cluster || 0)) {
                this.currentIdx++;
                this._stats.total = Math.max(1, this._stats.total - 1);
                nextQ = this.questions[this.currentIdx];
            }
        },

        _play() {
            if (this.currentIdx >= this.questions.length
                && this.currentCluster >= this.maxCluster - 1) {
                // ja acabou tudo
                return;
            }
            // Se saiu do adjust mode, salva preset e reseta o grafico
            if (this._adjustMode) {
                this._saveZoomPreset();
                this._adjustMode = false;
                this.currentCluster = -1;
                this.lesson.clusters = [];
                Viewer.lesson.clusters = [];
                Viewer.currentIdx = -1;
                Viewer.viewStart = 0;
                Viewer.draw();
            }
            this.isPlaying = true;
            // Skip perguntas ja passadas (cc > at). Se cc == at exato,
            // mostra pergunta direto sem incrementar cc.
            this._skipPassedQuestions();
            const nextQ = this.questions[this.currentIdx];
            if (nextQ && this.currentCluster === (nextQ.at_cluster || 0)) {
                this._pause();
                setTimeout(() => this._showQuestion(nextQ), 350);
                return;
            }
            const icon = document.getElementById('q-play-icon');
            const txt = document.getElementById('q-play-text');
            if (icon) icon.innerHTML = '&#10074;&#10074;';
            if (txt) txt.textContent = 'Pausar';
            this._tick();
        },

        _pause() {
            this.isPlaying = false;
            if (this._playTimer) {
                clearTimeout(this._playTimer);
                this._playTimer = null;
            }
            const icon = document.getElementById('q-play-icon');
            const txt = document.getElementById('q-play-text');
            if (icon) icon.innerHTML = '&#9654;';
            if (txt) txt.textContent = 'Continuar';
        },

        _tick() {
            if (!this.isPlaying) return;
            // Avanca 1 cluster ANTES de checar pergunta, pra que o cluster
            // 'at_cluster' seja VISIVEL quando a pergunta aparece (o aluno
            // precisa ver o cluster anterior mencionado na pergunta).
            if (this.currentCluster + 1 >= this.maxCluster) {
                // Sem mais clusters no dia atual. Se ainda tem perguntas,
                // tenta trocar pra outro dia (dataset_idx+1). Se nao tem
                // mais datasets disponiveis, encerra.
                if (this.currentIdx < this.questions.length) {
                    if (this._trySwitchToNextDataset()) {
                        this._playTimer = setTimeout(
                            () => this._tick(), this._speedMs);
                        return;
                    }
                }
                this._pause();
                this._showFinal();
                return;
            }
            this.currentCluster++;
            this.lesson.clusters = this.allClusters
                .slice(0, this.currentCluster + 1);
            Viewer.lesson.clusters = this.lesson.clusters;
            Viewer.currentIdx = this.currentCluster;
            // Ancora H: mantem o cluster atual dentro da tela (auto-scroll).
            // Ancora V: centraliza verticalmente no cluster atual.
            if (Viewer.anchorH) {
                const vc = Viewer.viewCount || 22;
                Viewer.viewStart = Math.max(
                    0, this.currentCluster - vc + 5);
            }
            if (Viewer.anchorV && this.allClusters[this.currentCluster]) {
                const cur = this.allClusters[this.currentCluster];
                const mid = (cur.high + cur.low) / 2;
                const base = Viewer._basePriceRange;
                if (base) {
                    Viewer.panY = mid - base.mid;
                }
            }
            // NOTA: nao reseta _basePriceRange aqui — queremos que o zoom
            // vertical fique TRAVADO no range pre-computado pelo
            // _lockViewerRange. Isso mantem a escala estavel conforme a
            // animacao avanca e preserva os ajustes do aluno.
            Viewer.draw();
            this._updateStatus();
            // Apos desenhar, skip perguntas ja passadas e pausa se estamos
            // EXATAMENTE no at_cluster (condicao estrita pra garantir que
            // o cluster referido na pergunta e o que esta visivel).
            this._skipPassedQuestions();
            const nextQ = this.questions[this.currentIdx];
            if (nextQ && this.currentCluster === (nextQ.at_cluster || 0)) {
                this._pause();
                setTimeout(() => this._showQuestion(nextQ), 350);
                return;
            }
            // Velocidade dinamica: se a proxima pergunta esta longe, acelera;
            // quando faltar ~10 clusters, volta pra velocidade normal pro
            // aluno conseguir acompanhar.
            let speed = this._speedMs;
            if (nextQ) {
                const dist = (nextQ.at_cluster || 0) - this.currentCluster;
                if (dist > 20) {
                    speed = Math.max(40, Math.round(this._speedMs / 6));
                    this._ffActive = true;
                } else if (dist > 10) {
                    speed = Math.max(80, Math.round(this._speedMs / 2));
                    this._ffActive = true;
                } else {
                    this._ffActive = false;
                }
            } else {
                this._ffActive = false;
            }
            this._playTimer = setTimeout(() => this._tick(), speed);
        },

        _trySwitchToNextDataset() {
            const shared = this.lesson._shared || this.lesson;
            const datasets = shared.datasets || [];
            const curIdx = this._datasetIdx != null ? this._datasetIdx : 0;
            const nextIdx = curIdx + 1;
            if (nextIdx >= datasets.length) return false;
            const ds = datasets[nextIdx];
            const variants = ds && ds.variants || [];
            let variant = variants.find(v =>
                Math.abs(v.step - 0.150) < 0.0001 && v.delta === 1500);
            if (!variant) variant = variants[0];
            if (!variant) return false;
            // Ajusta questions restantes: os at_cluster do quiz foram calculados
            // com base no dataset_idx original. Pra continuar com o novo dia,
            // precisamos reescrever o at_cluster / reveal_cluster relativos ao
            // NOVO dia. Por simplicidade, marcamos as perguntas restantes como
            // 'stale' (usam indices do dia antigo) e pulamos elas — dataset
            // novo roda ate o fim animando, sem perguntas.
            this._log('Trocando pro dataset ' + nextIdx + ' (dia ' + (ds.day_label || '?') + ')');
            this._datasetIdx = nextIdx;
            this.allClusters = variant.clusters || [];
            this.maxCluster = this.allClusters.length;
            this.lesson.price_step = variant.step;
            this.currentCluster = -1;
            this.lesson.clusters = [];
            Viewer.lesson.clusters = [];
            Viewer.currentIdx = -1;
            Viewer.viewStart = 0;
            this._lockViewerRange();
            // Marca perguntas restantes como 'do dia antigo' — nao dispararao
            this.questions = this.questions.slice(this.currentIdx);
            this.currentIdx = 0;
            // TODO: regenerar at_cluster/reveal_cluster contra o novo dia
            // (exigiria rodar detecao de padrao no cliente; por ora perguntas
            // ficam desativadas no novo dia. Pra multi-dia funcional seria
            // preciso pre-computar questoes pra cada dia disponivel e juntar).
            Viewer.draw();
            return true;
        },

        _log(msg) {
            const st = document.getElementById('q-status');
            if (st) st.innerHTML = '<i style="color:#88ccff;">' + msg + '</i>';
        },

        _lockViewerRange() {
            if (!this.allClusters || this.allClusters.length === 0) return;
            let hi = -Infinity, lo = Infinity;
            for (const c of this.allClusters) {
                if (c.high != null && c.high > hi) hi = c.high;
                if (c.low != null && c.low < lo) lo = c.low;
            }
            if (hi === -Infinity || lo === Infinity || hi <= lo) return;
            const mid = (hi + lo) / 2;
            const half = (hi - lo) / 2 * 1.12;  // 12% de margem
            Viewer._basePriceRange = { mid, half };
        },

        _updateStatus() {
            const st = document.getElementById('q-status');
            if (!st) return;
            const rem = Math.max(0, this.questions.length - this.currentIdx);
            const base = `Cluster ${this.currentCluster + 1}/${this.maxCluster} | Perguntas restantes: ${rem}`;
            if (this._ffActive) {
                const nextQ = this.questions[this.currentIdx];
                const dist = nextQ
                    ? (nextQ.at_cluster || 0) - this.currentCluster : 0;
                st.innerHTML = base + ' &nbsp; '
                    + '<span style="color:#ffcc66;">&#9193; Adiantando '
                    + `${dist} clusters ate a proxima pergunta</span>`;
            } else {
                st.textContent = base;
            }
            const ok = document.getElementById('q-correct');
            const err = document.getElementById('q-wrong');
            if (ok) ok.textContent = String(this._stats.correct);
            if (err) err.textContent = String(this._stats.wrong);
        },

        _showQuestion(q) {
            const opts = (q.options || []).map((opt, i) => `
                <button class="q-option" data-i="${i}" data-correct="${opt.correct ? '1' : '0'}">
                    <span class="q-opt-letter">${String.fromCharCode(65 + i)}</span>
                    <span class="q-opt-text">${this._esc(opt.text)}</span>
                </button>
            `).join('');
            FancyPopup.show({
                kind: 'question',
                placement: 'side',
                title: q._quiz_title || 'Pergunta',
                bodyHTML: `
                    <div class="q-question">${this._esc(q.question)}</div>
                    <div class="q-options-grid">${opts}</div>
                `,
                closable: false,
            });
            // Bind respostas
            setTimeout(() => {
                document.querySelectorAll('.q-option').forEach(btn => {
                    btn.addEventListener('click', (e) => {
                        const i = parseInt(btn.dataset.i, 10);
                        this._answer(q, i);
                    });
                });
            }, 0);
        },

        _answer(q, pickedIdx) {
            const picked = q.options[pickedIdx];
            const correctIdx = q.options.findIndex(o => o.correct);
            const correct = q.options[correctIdx];
            const isRight = picked && picked.correct === true;
            // Marca visual nas opcoes
            document.querySelectorAll('.q-option').forEach((b, i) => {
                b.disabled = true;
                if (i === correctIdx) b.classList.add('q-right');
                if (i === pickedIdx && !isRight) b.classList.add('q-wrong');
            });
            // Atualiza stats
            if (isRight) this._stats.correct++;
            else this._stats.wrong++;
            this.currentIdx++;
            // Fecha popup e revela o proximo cluster REAL com pulse
            setTimeout(() => {
                FancyPopup.hide();
                this._revealNextAndFeedback(q, picked, correct, isRight);
            }, 700);
        },

        _revealNextAndFeedback(q, picked, correct, isRight) {
            // Avanca ate reveal_cluster (o cluster que completa o padrao).
            // Em P.C/R.C/P.V/R.V o reveal e o cluster DEPOIS do meio, pra
            // mostrar contexto. O highlight vai no cluster do MEIO
            // (highlight_cluster) — onde o padrao se forma.
            const reveal = q.reveal_cluster != null
                ? q.reveal_cluster : (q.at_cluster + 1);
            const highlight = q.highlight_cluster != null
                ? q.highlight_cluster : reveal;
            if (reveal < this.maxCluster) {
                this.currentCluster = reveal;
                this.lesson.clusters = this.allClusters
                    .slice(0, this.currentCluster + 1);
                Viewer.lesson.clusters = this.lesson.clusters;
                Viewer.currentIdx = this.currentCluster;
                if (Viewer.anchorH) {
                    const vc = Viewer.viewCount || 22;
                    Viewer.viewStart = Math.max(
                        0, this.currentCluster - vc + 5);
                }
                if (Viewer.anchorV && this.allClusters[highlight]) {
                    const cur = this.allClusters[highlight];
                    const mid = (cur.high + cur.low) / 2;
                    const base = Viewer._basePriceRange;
                    if (base) Viewer.panY = mid - base.mid;
                }
                Viewer.draw();
                // Pulse verde (acerto) ou vermelho (erro) no cluster do MEIO
                // (o que forma o padrao — highlight), nao no ultimo revelado.
                const color = isRight ? '#22c55e' : '#ff4466';
                Viewer.startPulseHighlight(highlight, color, 3500);
            }
            // Espera o aluno absorver a revelacao visual, depois feedback popup
            setTimeout(() => {
                this._showFeedback(q, picked, correct, isRight);
            }, 1600);
        },

        _showFeedback(q, picked, correct, isRight) {
            const letterCorrect = q.options.indexOf(correct);
            const letterPicked = picked ? q.options.indexOf(picked) : -1;
            const letter = n => String.fromCharCode(65 + n);
            let body;
            if (isRight) {
                body = `
                    <div class="f-icon-wrap f-ok">
                        <div class="f-thumb">&#128077;</div>
                        <div class="f-stars">
                            <span>&starf;</span><span>&starf;</span>
                            <span>&starf;</span>
                        </div>
                    </div>
                    <h3>Parabens, voce acertou!</h3>
                    <p class="f-explain"><b>${this._esc(letter(letterCorrect))}</b>) ${this._esc(correct.text)}</p>
                    <p class="f-why">${this._esc(correct.explain_correct || '')}</p>
                `;
            } else {
                const pickedTxt = picked ? picked.text : '';
                const pickedLetter = picked ? letter(letterPicked) : '?';
                body = `
                    <div class="f-icon-wrap f-err">
                        <div class="f-thumb f-thumb-down">&#128078;</div>
                    </div>
                    <h3>Voce errou</h3>
                    <p class="f-picked">Voce escolheu:
                        <b>${this._esc(pickedLetter)}</b>) ${this._esc(pickedTxt)}</p>
                    <p class="f-why f-why-wrong">${this._esc(picked ? picked.explain_wrong || '' : '')}</p>
                    <div class="f-divider"></div>
                    <p class="f-correct-ribbon">Resposta correta:</p>
                    <p class="f-explain"><b>${this._esc(letter(letterCorrect))}</b>) ${this._esc(correct.text)}</p>
                    <p class="f-why">${this._esc(correct.explain_correct || '')}</p>
                `;
            }
            const quizTitle = q._quiz_title || 'Quiz';
            FancyPopup.show({
                kind: isRight ? 'success' : 'error',
                placement: 'side',
                title: isRight ? 'Acertou!' : 'Errou',
                bodyHTML: body,
                closable: true,
                shareContext: {
                    title: 'Compartilhar resultado do quiz',
                    preview: isRight
                        ? `Acabei de acertar uma pergunta de ${quizTitle} no Faculdade Trader! 💪`
                        : `Errei uma pergunta de ${quizTitle} mas ja aprendi o motivo! 📚`,
                },
                okText: this.currentIdx >= this.questions.length
                    ? 'Ver resultado final' : 'Proxima pergunta',
                onOk: () => {
                    FancyPopup.hide();
                    if (this.currentIdx >= this.questions.length) {
                        this._showFinal();
                    } else {
                        this._play();
                    }
                },
            });
            this._updateStatus();
        },

        _showFinal() {
            const pct = this._stats.total > 0
                ? Math.round(this._stats.correct * 100 / this._stats.total)
                : 0;
            const passed = pct >= 70;
            const body = `
                <div class="f-icon-wrap ${passed ? 'f-ok' : 'f-err'}">
                    <div class="f-thumb">${passed ? '&#128077;' : '&#128078;'}</div>
                    ${passed ? `<div class="f-stars">
                        <span>&starf;</span><span>&starf;</span><span>&starf;</span>
                    </div>` : ''}
                </div>
                <h3>${passed ? 'Quiz concluido!' : 'Quase la...'}</h3>
                <p class="f-final-score">
                    ${this._stats.correct} / ${this._stats.total} acertos
                    (${pct}%)
                </p>
                <p class="f-why">${passed
                    ? 'Voce dominou o conteudo. Parabens!'
                    : 'Revise as explicacoes e tente de novo. Voce chega la.'}</p>
            `;
            FancyPopup.show({
                kind: passed ? 'success' : 'error',
                placement: 'side',
                title: 'Resultado final',
                bodyHTML: body,
                closable: true,
                shareContext: {
                    title: 'Compartilhar meu resultado',
                    preview: `Terminei o quiz com ${this._stats.correct}/${this._stats.total} acertos (${pct}%)! 🎯`,
                },
                okText: 'Voltar para a pagina inicial',
                onOk: () => {
                    window.location.href = '/';
                },
            });
            this._persistProgress();
        },

        _persistProgress() {
            try {
                const PROG_KEY = 'fac_trader_progress_v1';
                const raw = localStorage.getItem(PROG_KEY) || '{}';
                const prog = JSON.parse(raw);
                if (!prog[this.lessonId]) prog[this.lessonId] = {};
                prog[this.lessonId].viewed = true;
                prog[this.lessonId].completed = true;
                prog[this.lessonId].quiz_score =
                    `${this._stats.correct}/${this._stats.total}`;
                localStorage.setItem(PROG_KEY, JSON.stringify(prog));
            } catch {}
        },

        _renderError(msg) {
            const area = document.getElementById('narration-area');
            if (!area) return;
            area.innerHTML = `<div class="quiz-panel">
                <h2>Quiz</h2>
                <p style="color:#ff8aa3;">${this._esc(msg)}</p>
                <a class="q-btn" href="/?cat=quiz">Voltar</a>
            </div>`;
        },

        _esc(s) {
            const d = document.createElement('div');
            d.textContent = s == null ? '' : String(s);
            return d.innerHTML;
        },
    };

    window.QuizPlay = QuizPlay;
})();
