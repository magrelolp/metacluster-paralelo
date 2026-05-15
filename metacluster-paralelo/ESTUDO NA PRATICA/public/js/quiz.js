/*
 * Quiz + progresso do aluno (localStorage).
 * Le itens de lesson.quizzes: [{ at_cluster, question, options, correct, explanation }]
 * Dispara um quiz quando o cluster atual chega no at_cluster.
 */
(function() {
    'use strict';

    const PROG_KEY = 'fac_trader_progress_v1';

    function loadProgress() {
        try { return JSON.parse(localStorage.getItem(PROG_KEY) || '{}'); }
        catch { return {}; }
    }
    function saveProgress(data) {
        try { localStorage.setItem(PROG_KEY, JSON.stringify(data)); }
        catch {}
    }

    const Quiz = {
        lesson: null,
        lessonId: null,
        activeQuiz: null,
        answered: {},
        onBlock: null,
        onUnblock: null,
        onCompleteLesson: null,

        init(lesson, lessonId) {
            this.lesson = lesson;
            this.lessonId = lessonId;
            this.activeQuiz = null;
            this.answered = {};
            const prog = loadProgress();
            const lp = prog[this.lessonId] || {};
            if (lp.answered) this.answered = lp.answered;
        },

        checkAtCluster(idx) {
            const quizzes = this.lesson.quizzes || [];
            for (const q of quizzes) {
                if (q.at_cluster === idx && !this.answered[q.at_cluster]) {
                    this.show(q);
                    return true;
                }
            }
            return false;
        },

        show(q) {
            this.activeQuiz = q;
            const area = document.getElementById('quiz-area');
            if (!area) return;
            area.innerHTML = `
                <div class="quiz-box">
                    <div class="q-title">&#x2753; Quiz</div>
                    <div class="q-body">${this._esc(q.question)}</div>
                    <div class="q-options">
                        ${q.options.map((opt, i) =>
                            `<button data-i="${i}">${this._esc(opt)}</button>`).join('')}
                    </div>
                    <div class="q-feedback" id="q-feedback"></div>
                </div>`;
            area.querySelectorAll('.q-options button').forEach(btn => {
                btn.addEventListener('click', (e) =>
                    this._answer(parseInt(e.target.dataset.i, 10), btn));
            });
            if (this.onBlock) this.onBlock();
        },

        _answer(pickedIdx, btnEl) {
            const q = this.activeQuiz;
            if (!q) return;
            const correct = pickedIdx === q.correct;
            const allBtns = document.querySelectorAll('#quiz-area .q-options button');
            allBtns.forEach((b, i) => {
                b.disabled = true;
                if (i === q.correct) b.classList.add('correct');
                else if (i === pickedIdx) b.classList.add('wrong');
            });
            const fb = document.getElementById('q-feedback');
            fb.innerHTML = (correct
                ? '<strong style="color:#4ddb9a;">Correto!</strong> '
                : '<strong style="color:#ff8aa3;">Quase la.</strong> ')
                + this._esc(q.explanation || '');
            fb.classList.add('show');

            this.answered[q.at_cluster] = { picked: pickedIdx, correct };
            this._persist(correct);

            setTimeout(() => {
                this.activeQuiz = null;
                if (this.onUnblock) this.onUnblock();
            }, 1200);
        },

        _persist(correct) {
            const prog = loadProgress();
            if (!prog[this.lessonId]) prog[this.lessonId] = { viewed: true };
            prog[this.lessonId].viewed = true;
            prog[this.lessonId].answered = this.answered;
            const total = (this.lesson.quizzes || []).length;
            const ok = Object.values(this.answered).filter(a => a.correct).length;
            prog[this.lessonId].quiz_score = total ? `${ok}/${total}` : null;
            saveProgress(prog);
        },

        markCompleted() {
            const prog = loadProgress();
            if (!prog[this.lessonId]) prog[this.lessonId] = {};
            prog[this.lessonId].viewed = true;
            prog[this.lessonId].completed = true;
            saveProgress(prog);
            if (this.onCompleteLesson) this.onCompleteLesson();
        },

        markViewed() {
            const prog = loadProgress();
            if (!prog[this.lessonId]) prog[this.lessonId] = {};
            prog[this.lessonId].viewed = true;
            saveProgress(prog);
        },

        isActive() { return this.activeQuiz != null; },

        clearArea() {
            const area = document.getElementById('quiz-area');
            if (area) area.innerHTML = '';
            this.activeQuiz = null;
        },

        _esc(s) {
            const div = document.createElement('div');
            div.textContent = s == null ? '' : String(s);
            return div.innerHTML;
        },
    };

    window.Quiz = Quiz;
})();
