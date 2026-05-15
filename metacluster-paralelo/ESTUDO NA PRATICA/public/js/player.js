/*
 * Player: carrega a aula, controla play/pause/step/timeline, exibe narracoes.
 * Nao sabe nada de engine - so orquestra Viewer + Quiz a partir do JSON.
 */
(function() {
    'use strict';

    const PlayerState = {
        lesson: null,
        lessonId: null,
        playing: false,
        speed: 1,
        stepMs: 900,
        timer: null,
        maxIdx: 0,
    };

    function qs(id) { return document.getElementById(id); }

    function setPlayIcon(playing) {
        qs('btn-play').innerHTML = playing ? '&#10074;&#10074;' : '&#9654;';
    }

    function showModal(title, body, onClose) {
        qs('modal-title').textContent = title;
        qs('modal-body').textContent = body;
        const modal = qs('modal');
        modal.classList.add('show');
        const closer = () => {
            modal.classList.remove('show');
            qs('modal-close').removeEventListener('click', closer);
            if (onClose) onClose();
        };
        qs('modal-close').addEventListener('click', closer);
    }

    function updateTimeline() {
        const total = PlayerState.maxIdx + 1;
        const cur = Math.max(0, Viewer.currentIdx + 1);
        qs('timeline').max = total - 1;
        qs('timeline').value = Math.max(0, Viewer.currentIdx);
        qs('timeline-label').textContent = `${cur} / ${total}`;
    }

    function esc(s) {
        const d = document.createElement('div');
        d.textContent = s == null ? '' : String(s);
        return d.innerHTML;
    }

    function renderClusterInfo(idx) {
        const area = qs('cluster-details');
        const nosel = qs('no-selection');
        if (PlayerState.lesson && PlayerState.lesson.mode === 'formation') {
            area.style.display = 'none';
            nosel.innerHTML = '<strong>Modo formacao</strong>' +
                'Aperte play para ver cada parte do cluster ser construida.<br>' +
                'Use os botoes &laquo; e &raquo; para avancar passo a passo.';
            nosel.style.display = '';
            return;
        }
        const cl = Viewer.getCluster(idx);
        if (!cl) {
            area.style.display = 'none';
            nosel.style.display = '';
            return;
        }
        nosel.style.display = 'none';
        area.style.display = '';
        const isBuy = cl.side >= 0;
        const dirLabel = isBuy
            ? '<span class="value buy">COMPRA</span>'
            : '<span class="value sell">VENDA</span>';
        const delta = (cl.delta || 0);
        const deltaTxt = (delta >= 0 ? '+' : '') + delta;
        const markers = (cl.markers && cl.markers.length)
            ? cl.markers.map(m => esc(m)).join(', ')
            : '<span style="opacity:0.6;">nenhum</span>';
        area.innerHTML = `
            <div class="cluster-info">
                <div><span class="label">Cluster #</span><span class="value">${cl.idx}</span></div>
                <div><span class="label">Hora</span><span class="value">${esc(cl.t || '')}</span></div>
                <div><span class="label">Direcao</span>${dirLabel}</div>
                <div><span class="label">OHLC</span><span class="value">${cl.open.toFixed(2)} / ${cl.high.toFixed(2)} / ${cl.low.toFixed(2)} / ${cl.close.toFixed(2)}</span></div>
                <div><span class="label">POC</span><span class="value">${cl.poc != null ? cl.poc.toFixed(2) : '-'}</span></div>
                <div><span class="label">Delta</span><span class="value ${delta >= 0 ? 'buy' : 'sell'}">${deltaTxt}</span></div>
                <div><span class="label">Ask/Bid</span><span class="value">${cl.ask || 0} / ${cl.bid || 0}</span></div>
                <div><span class="label">Markers</span><span class="value">${markers}</span></div>
            </div>
        `;
    }

    function renderNarrationForIdx(idx) {
        const area = qs('narration-area');
        area.innerHTML = '';
        if (!PlayerState.lesson) return;

        if (PlayerState.lesson.mode === 'formation') {
            const steps = PlayerState.lesson.steps || [];
            const step = steps[idx];
            if (step && step.narration) {
                area.insertAdjacentHTML('beforeend', `
                    <div class="narration-box">
                        <div class="title">${esc(step.narration.title || '')}</div>
                        <p>${esc(step.narration.body || '')}</p>
                    </div>
                `);
            }
            return;
        }

        const entries = PlayerState.lesson.entries || [];
        const pauses = PlayerState.lesson.pauses || [];

        for (const e of entries) {
            if (e.at_cluster === idx) {
                const cls = e.dir === 'BUY' ? 'buy' : 'sell';
                const resultBadge = e.result
                    ? ` <span style="float:right;font-size:11px;padding:2px 8px;border-radius:10px;background:${e.result === 'WIN' ? '#22a06b' : '#c44'};color:#fff;">${e.result}</span>`
                    : '';
                area.insertAdjacentHTML('beforeend', `
                    <div class="narration-box ${cls}">
                        <div class="title">${e.dir} ${resultBadge}</div>
                        <p><strong>${esc(e.narration_title || 'Entrada')}</strong></p>
                        <p>${esc(e.narration_body || '')}</p>
                        <p style="font-family:var(--font-mono);font-size:12px;margin-top:8px;opacity:0.8;">
                            Entry: ${e.entry.toFixed(2)} &nbsp; TP: ${e.tp.toFixed(2)} &nbsp; SL: ${e.sl.toFixed(2)}
                        </p>
                    </div>
                `);
            }
        }
        for (const p of pauses) {
            if (p.at_cluster === idx) {
                area.insertAdjacentHTML('beforeend', `
                    <div class="narration-box">
                        <div class="title">${esc(p.title || 'Observacao')}</div>
                        <p>${esc(p.body || '')}</p>
                    </div>
                `);
            }
        }
    }

    function shouldAutoPause(idx) {
        if (PlayerState.lesson.mode === 'formation') return true;
        const entries = (PlayerState.lesson.entries || []).some(e => e.at_cluster === idx);
        const pauses = (PlayerState.lesson.pauses || []).some(p => p.at_cluster === idx);
        const quiz = (PlayerState.lesson.quizzes || []).some(q => q.at_cluster === idx);
        return entries || pauses || quiz;
    }

    function tick() {
        if (!PlayerState.playing) return;
        if (Viewer.currentIdx >= PlayerState.maxIdx) {
            pause();
            onFinish();
            return;
        }
        stepForward();
        if (Quiz.isActive()) return;
        if (shouldAutoPause(Viewer.currentIdx)) {
            pause();
        }
    }

    function stepForward() {
        const newIdx = Math.min(PlayerState.maxIdx, Viewer.currentIdx + 1);
        Viewer.setCurrentIdx(newIdx);
        updateTimeline();
        renderClusterInfo(newIdx);
        renderNarrationForIdx(newIdx);
        Quiz.checkAtCluster(newIdx);
    }

    function stepBack() {
        const newIdx = Math.max(-1, Viewer.currentIdx - 1);
        Viewer.setCurrentIdx(newIdx);
        updateTimeline();
        renderClusterInfo(newIdx);
        renderNarrationForIdx(newIdx);
    }

    function play() {
        if (Quiz.isActive()) return;
        if (Viewer.currentIdx >= PlayerState.maxIdx) {
            Viewer.setCurrentIdx(-1);
        }
        PlayerState.playing = true;
        setPlayIcon(true);
        clearInterval(PlayerState.timer);
        PlayerState.timer = setInterval(tick,
            Math.max(100, PlayerState.stepMs / PlayerState.speed));
    }

    function pause() {
        PlayerState.playing = false;
        setPlayIcon(false);
        clearInterval(PlayerState.timer);
        PlayerState.timer = null;
    }

    function restart() {
        pause();
        Quiz.answered = {};
        Quiz.clearArea();
        Viewer.setCurrentIdx(-1);
        qs('narration-area').innerHTML = '';
        renderClusterInfo(-1);
        updateTimeline();
    }

    function onFinish() {
        Quiz.markCompleted();
        const total = (PlayerState.lesson.quizzes || []).length;
        const ok = Object.values(Quiz.answered).filter(a => a.correct).length;
        const msg = total
            ? `Voce concluiu "${PlayerState.lesson.title}".\nPontuacao do quiz: ${ok}/${total}.`
            : `Voce concluiu "${PlayerState.lesson.title}".`;
        showModal('Aula concluida!', msg);
    }

    function bindControls() {
        qs('btn-play').addEventListener('click', () => {
            PlayerState.playing ? pause() : play();
        });
        qs('btn-prev').addEventListener('click', () => { pause(); stepBack(); });
        qs('btn-next').addEventListener('click', () => { pause(); stepForward(); });
        qs('btn-restart').addEventListener('click', restart);
        document.querySelectorAll('.speed button').forEach(btn => {
            btn.addEventListener('click', (e) => {
                PlayerState.speed = parseFloat(e.target.dataset.speed);
                document.querySelectorAll('.speed button')
                    .forEach(b => b.classList.remove('active'));
                e.target.classList.add('active');
                if (PlayerState.playing) play();
            });
        });
        qs('timeline').addEventListener('input', (e) => {
            pause();
            const idx = parseInt(e.target.value, 10);
            Viewer.setCurrentIdx(idx);
            updateTimeline();
            renderClusterInfo(idx);
            renderNarrationForIdx(idx);
        });
        document.addEventListener('keydown', (e) => {
            if (e.target.tagName === 'INPUT') return;
            if (e.code === 'Space') {
                e.preventDefault();
                PlayerState.playing ? pause() : play();
            } else if (e.code === 'ArrowRight') {
                pause(); stepForward();
            } else if (e.code === 'ArrowLeft') {
                pause(); stepBack();
            }
        });

        Viewer.onClusterClick = (idx) => {
            renderClusterInfo(idx);
        };
        Quiz.onBlock = () => pause();
        Quiz.onUnblock = () => { /* fica pausado, usuario clica play */ };
    }

    // Se a aula tiver data_ref, carrega o dataset compartilhado e merge
    // em lesson.datasets. Isso permite que varios exercicios reusem o
    // mesmo pool de ~8MB de dias reais sem duplicacao no servidor.
    function resolveDataRef(lesson) {
        if (!lesson || !lesson.data_ref) return Promise.resolve(lesson);
        return fetch('/data/aulas/' + encodeURIComponent(lesson.data_ref)
                     + '.json', { cache: 'no-store' })
            .then(r => {
                if (!r.ok) throw new Error(
                    'Dataset compartilhado nao encontrado: ' + lesson.data_ref);
                return r.json();
            })
            .then(shared => {
                if (Array.isArray(shared.datasets)) {
                    lesson.datasets = shared.datasets;
                }
                return lesson;
            });
    }

    function loadLesson(id) {
        // quiz_multi: lesson sintetica (sem JSON proprio). quiz_play.js le
        // ?types=ec,pv da URL e baixa cada quiz_{type}.json. Precisa de
        // data_ref default pra carregar o dataset compartilhado.
        const loadPromise = id === 'quiz_multi'
            ? Promise.resolve({
                id: 'quiz_multi',
                title: 'Quiz combinado',
                mode: 'quiz',
                data_ref: 'demo_dias_reais',
                questions: [],
            })
            : fetch('/data/aulas/' + encodeURIComponent(id) + '.json',
                    { cache: 'no-store' })
                .then(r => {
                    if (!r.ok) throw new Error('Aula nao encontrada: ' + id);
                    return r.json();
                });
        loadPromise
            .then(lesson => resolveDataRef(lesson))
            .then(lesson => {
                PlayerState.lesson = lesson;
                PlayerState.lessonId = id;
                PlayerState.maxIdx = lesson.mode === 'formation'
                    ? (lesson.steps || []).length - 1
                    : lesson.mode === 'exercise'
                        ? 0
                        : (lesson.clusters || []).length - 1;
                qs('lesson-title').textContent = lesson.title || id;
                qs('lesson-subtitle').textContent =
                    (lesson.symbol || '') +
                    (lesson.subtitle ? ' - ' + lesson.subtitle : '');

                // Atualiza back-link pra refletir a categoria da aula.
                // Exercicios/Quizzes voltam pra /?cat=xxx (filtro ativo),
                // demais voltam pra pagina inicial.
                const back = document.getElementById('back-link');
                if (back) {
                    if (lesson.mode === 'exercise') {
                        back.innerHTML = '&larr; Todos os Exercicios';
                        back.href = '/?cat=exercicios';
                    } else if (lesson.mode === 'quiz') {
                        back.innerHTML = '&larr; Pagina inicial';
                        back.href = '/';
                    } else {
                        back.innerHTML = '&larr; Todas as aulas';
                        back.href = '/';
                    }
                }

                if (lesson.mode === 'exercise') {
                    Exercise.init(lesson, id);
                    return;
                }
                if (lesson.mode === 'quiz') {
                    if (window.QuizPlay) QuizPlay.init(lesson, id);
                    return;
                }

                Viewer.init(lesson);
                Quiz.init(lesson, id);
                Quiz.markViewed();
                bindControls();
                updateTimeline();
                renderClusterInfo(-1);
            })
            .catch(err => {
                qs('lesson-title').textContent = 'Erro';
                qs('lesson-subtitle').textContent = err.message;
            });
    }

    const params = new URLSearchParams(window.location.search);
    const lessonId = params.get('id') || 'demo_intro';
    loadLesson(lessonId);
})();
