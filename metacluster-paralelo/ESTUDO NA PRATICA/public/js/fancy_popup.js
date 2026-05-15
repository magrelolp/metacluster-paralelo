/*
 * FancyPopup: popup modal centralizado, position:fixed (funciona em
 * fullscreen), backdrop escurecido, com variantes:
 *   - success: borda verde, fundo esverdeado
 *   - error: borda rosa, fundo avermelhado
 *   - question: borda amarela (quiz)
 *   - info: borda cinza
 *
 * API:
 *   FancyPopup.show({ kind, title, bodyHTML, closable, okText, onOk, onClose })
 *   FancyPopup.hide()
 *
 * Reutilizado por quiz_play.js e exercise.js (novo formato de feedback).
 */
(function() {
    'use strict';

    const FancyPopup = {
        _current: null,
        _backdrop: null,

        show(opts) {
            opts = opts || {};
            this.hide();  // fecha anterior se houver
            const kind = opts.kind || 'info';
            const placement = opts.placement || 'center';
            const bd = document.createElement('div');
            const classes = ['fp-backdrop', 'fp-placement-' + placement];
            // Detecta fullscreen do viewer pra posicionar o popup menor
            // no canto superior esquerdo (em vez de direita)
            if (document.querySelector('.viewer-page.fullscreen')) {
                classes.push('fp-fullscreen');
            }
            bd.className = classes.join(' ');
            const shareBtn = opts.onShare || opts.shareContext
                ? `<button class="fp-share" title="Compartilhar com amigos"
                        aria-label="Compartilhar">&#x1F4E4;</button>`
                : '';
            bd.innerHTML = `
                <div class="fp-box fp-${kind}">
                    ${shareBtn}
                    ${opts.closable ? `<button class="fp-close"
                        aria-label="Fechar">&#x2715;</button>` : ''}
                    ${opts.title ? `<div class="fp-title">${opts.title}</div>` : ''}
                    <div class="fp-body">${opts.bodyHTML || ''}</div>
                    ${opts.okText ? `<div class="fp-actions">
                        <button class="fp-ok">${opts.okText}</button>
                    </div>` : ''}
                </div>
            `;
            document.body.appendChild(bd);
            if (shareBtn) {
                bd.querySelector('.fp-share').addEventListener('click',
                    (e) => {
                        e.stopPropagation();
                        if (typeof opts.onShare === 'function') {
                            opts.onShare();
                        } else if (window.Social && opts.shareContext) {
                            window.Social.showShareDialog(opts.shareContext);
                        }
                    });
            }
            const box = bd.querySelector('.fp-box');
            // Binds
            if (opts.closable) {
                bd.querySelector('.fp-close').addEventListener('click', () => {
                    this.hide();
                    if (typeof opts.onClose === 'function') opts.onClose();
                });
            }
            if (opts.okText) {
                bd.querySelector('.fp-ok').addEventListener('click', () => {
                    if (typeof opts.onOk === 'function') opts.onOk();
                    else this.hide();
                });
            }
            // Drag handle: box draggable exceto sobre botoes/controls
            this._makeDraggable(box);
            // Esconde backdrop click se opts.closable === false
            bd.addEventListener('click', (e) => {
                if (e.target === bd && opts.closable) {
                    this.hide();
                    if (typeof opts.onClose === 'function') opts.onClose();
                }
            });
            this._backdrop = bd;
            this._current = opts;
            // Animacao de entrada
            requestAnimationFrame(() => bd.classList.add('show'));
            return bd;
        },

        hide() {
            if (this._backdrop) {
                try { this._backdrop.remove(); } catch {}
                this._backdrop = null;
            }
            this._current = null;
        },

        _makeDraggable(box) {
            if (!box) return;
            let drag = null;
            const onDown = (e) => {
                if (e.button !== 0) return;
                const t = e.target;
                if (t.closest('.fp-close, .fp-ok, .q-option, button, a, input, select, textarea')) return;
                const rect = box.getBoundingClientRect();
                // "Trava" posicao atual
                box.style.position = 'fixed';
                box.style.left = rect.left + 'px';
                box.style.top = rect.top + 'px';
                box.style.transform = 'none';
                box.style.margin = '0';
                drag = {
                    offsetX: e.clientX - rect.left,
                    offsetY: e.clientY - rect.top,
                };
                box.style.cursor = 'grabbing';
                e.preventDefault();
            };
            const onMove = (e) => {
                if (!drag) return;
                const vw = window.innerWidth, vh = window.innerHeight;
                const w = box.offsetWidth, h = box.offsetHeight;
                let nx = e.clientX - drag.offsetX;
                let ny = e.clientY - drag.offsetY;
                nx = Math.max(0, Math.min(vw - w, nx));
                ny = Math.max(0, Math.min(vh - h, ny));
                box.style.left = nx + 'px';
                box.style.top = ny + 'px';
            };
            const onUp = () => {
                if (drag) {
                    drag = null;
                    box.style.cursor = '';
                }
            };
            box.addEventListener('mousedown', onDown);
            window.addEventListener('mousemove', onMove);
            window.addEventListener('mouseup', onUp);
        },
    };

    window.FancyPopup = FancyPopup;
})();
