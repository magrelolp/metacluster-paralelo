/*
 * Social: amigos imaginarios + ranking imaginario do Faculdade Trader.
 * Todas as "interacoes" sao simuladas (nao ha backend). Pronto pra
 * integrar com o site principal quando o aluno tiver login de verdade.
 *
 * Exports: window.Social.{ getFriends, showShareDialog, openRanking }
 */
(function() {
    'use strict';

    // Lista de amigos fake. Cada um com uma cor de avatar unica.
    const FRIENDS = [
        { name: 'Ana Silva', emoji: '👩', color: '#ff6b8a' },
        { name: 'Bruno Costa', emoji: '👨', color: '#4da3ff' },
        { name: 'Carla Santos', emoji: '👩', color: '#4ddb9a' },
        { name: 'Diego Almeida', emoji: '👨', color: '#ffcc66' },
        { name: 'Fernanda Lima', emoji: '👩', color: '#ff8844' },
        { name: 'Gabriel Souza', emoji: '👨', color: '#22c55e' },
        { name: 'Helena Martins', emoji: '👩', color: '#a855f7' },
        { name: 'Igor Oliveira', emoji: '👨', color: '#14b8a6' },
        { name: 'Julia Castro', emoji: '👩', color: '#ec4899' },
        { name: 'Lucas Ferreira', emoji: '👨', color: '#06b6d4' },
        { name: 'Mariana Rocha', emoji: '👩', color: '#f97316' },
        { name: 'Pedro Nunes', emoji: '👨', color: '#8b5cf6' },
    ];

    // Ranking imaginario com stats. O aluno aparece como "Voce" no topo
    // quando tem progresso local (simulado pelo storage).
    const RANKING = [
        { rank: 1, name: 'Gabriel Souza', emoji: '🥇', xp: 4820, acc: 94, ex: 187 },
        { rank: 2, name: 'Ana Silva', emoji: '🥈', xp: 4560, acc: 91, ex: 172 },
        { rank: 3, name: 'Carla Santos', emoji: '🥉', xp: 4310, acc: 89, ex: 165 },
        { rank: 4, name: 'Diego Almeida', emoji: '⭐', xp: 3940, acc: 87, ex: 152 },
        { rank: 5, name: 'Mariana Rocha', emoji: '⭐', xp: 3720, acc: 86, ex: 147 },
        { rank: 6, name: 'Pedro Nunes', emoji: '⭐', xp: 3450, acc: 84, ex: 138 },
        { rank: 7, name: 'Julia Castro', emoji: '⭐', xp: 3280, acc: 83, ex: 129 },
        { rank: 8, name: 'Bruno Costa', emoji: '⭐', xp: 3090, acc: 82, ex: 121 },
        { rank: 9, name: 'Helena Martins', emoji: '⭐', xp: 2860, acc: 80, ex: 115 },
        { rank: 10, name: 'Fernanda Lima', emoji: '⭐', xp: 2640, acc: 78, ex: 108 },
        { rank: 11, name: 'Igor Oliveira', emoji: '⭐', xp: 2490, acc: 77, ex: 102 },
        { rank: 12, name: 'Lucas Ferreira', emoji: '⭐', xp: 2310, acc: 75, ex: 96 },
    ];

    function _esc(s) {
        const d = document.createElement('div');
        d.textContent = s == null ? '' : String(s);
        return d.innerHTML;
    }

    function _getMyStats() {
        try {
            const raw = localStorage.getItem('fac_trader_progress_v1') || '{}';
            const prog = JSON.parse(raw);
            let ok = 0, wrong = 0, completed = 0;
            for (const k of Object.keys(prog)) {
                const p = prog[k] || {};
                if (p.completed) completed++;
                const s = p.exercise_stats;
                if (s) {
                    ok += s.ok || 0;
                    wrong += s.wrong || 0;
                }
            }
            const total = ok + wrong;
            const acc = total > 0 ? Math.round(ok * 100 / total) : 0;
            const xp = ok * 25 + completed * 100;  // formula simples de XP
            return { xp, acc, ex: total, completed };
        } catch { return { xp: 0, acc: 0, ex: 0, completed: 0 }; }
    }

    const Social = {
        getFriends() { return FRIENDS; },
        getRanking() { return RANKING; },
        getMyStats: _getMyStats,

        // Abre popup com lista de amigos pra compartilhar um resultado
        showShareDialog(ctx) {
            ctx = ctx || {};
            const title = ctx.title || 'Compartilhar resultado';
            const preview = ctx.preview || '';
            const friends = FRIENDS.map(f => `
                <div class="sh-friend">
                    <div class="sh-avatar" style="background:${f.color};">
                        ${f.emoji}
                    </div>
                    <div class="sh-name">${_esc(f.name)}</div>
                    <button class="sh-btn" data-name="${_esc(f.name)}">
                        Enviar
                    </button>
                </div>
            `).join('');
            const bodyHTML = `
                <div class="sh-preview">${_esc(preview)}</div>
                <div class="sh-friends-list">${friends}</div>
                <div class="sh-toast" id="sh-toast"></div>
            `;
            window.FancyPopup.show({
                kind: 'info',
                placement: 'center',
                title: title,
                bodyHTML: bodyHTML,
                closable: true,
                okText: 'Fechar',
                onOk: () => window.FancyPopup.hide(),
            });
            setTimeout(() => {
                document.querySelectorAll('.sh-btn').forEach(btn => {
                    btn.addEventListener('click', (e) => {
                        const name = btn.dataset.name;
                        btn.textContent = '✓ Enviado';
                        btn.disabled = true;
                        btn.classList.add('sh-btn-sent');
                        const toast = document.getElementById('sh-toast');
                        if (toast) {
                            toast.textContent =
                                `Resultado compartilhado com ${name}!`;
                            toast.classList.add('show');
                            setTimeout(() => toast.classList.remove('show'), 2200);
                        }
                    });
                });
            }, 0);
        },

        // Abre modal com o ranking imaginario
        openRanking() {
            const me = _getMyStats();
            // Coloca "Voce" na posicao baseada no XP comparado ao ranking
            const myRank = RANKING.findIndex(r => me.xp > r.xp) + 1;
            const myEntry = {
                rank: myRank > 0 ? myRank : RANKING.length + 1,
                name: 'Voce',
                emoji: '🙂',
                xp: me.xp,
                acc: me.acc,
                ex: me.ex,
                isMe: true,
            };
            const withMe = [...RANKING];
            if (myRank > 0) {
                withMe.splice(myRank - 1, 0, myEntry);
                // Re-numera as posicoes apos voce
                for (let i = myRank; i < withMe.length; i++) {
                    withMe[i].rank = i + 1;
                }
            } else {
                withMe.push(myEntry);
            }
            const top = withMe.slice(0, 15);
            const rows = top.map(r => `
                <div class="rk-row ${r.isMe ? 'rk-me' : ''} ${r.rank <= 3 ? 'rk-top3' : ''}">
                    <div class="rk-rank">${r.emoji} <b>#${r.rank}</b></div>
                    <div class="rk-name">${_esc(r.name)}</div>
                    <div class="rk-xp">${r.xp} XP</div>
                    <div class="rk-acc">${r.acc}% acertos</div>
                    <div class="rk-ex">${r.ex} respondidas</div>
                </div>
            `).join('');
            const bodyHTML = `
                <div class="rk-subtitle">Top 15 alunos da semana</div>
                <div class="rk-header">
                    <span>Rank</span>
                    <span>Aluno</span>
                    <span>XP</span>
                    <span>Precisao</span>
                    <span>Respondidas</span>
                </div>
                <div class="rk-list">${rows}</div>
                <div class="rk-footer">
                    XP acumula: 25 por acerto + 100 por exercicio/quiz
                    concluido. Ranking atualiza diariamente.
                </div>
            `;
            window.FancyPopup.show({
                kind: 'info',
                placement: 'center',
                title: '🏆 Ranking da Faculdade Trader',
                bodyHTML: bodyHTML,
                closable: true,
                okText: 'Fechar',
                onOk: () => window.FancyPopup.hide(),
            });
        },
    };

    window.Social = Social;
})();
