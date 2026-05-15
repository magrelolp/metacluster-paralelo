/*
 * Viewer canvas-only (read-only). Recebe JSON pre-computado e desenha.
 * Nao contem NENHUMA logica de engine: sem formula de volume, sem regra
 * de fechamento, sem deteccao de padroes. Apenas rendering.
 */
(function() {
    'use strict';

    const CANVAS_ID = 'chart';
    // COLORS e mutavel e exposto via window.__VIEWER_COLORS pra permitir
    // que o modulo Theme (theme.js) aplique personalizacoes do aluno.
    // Valores aqui sao os defaults; Theme.init() pode sobrescreve-los.
    const COLORS = {
        bg: '#000000',
        grid: '#1a2332',
        gridText: '#5d6b7f',
        bgBuy: 'rgba(34, 197, 94, 0.08)',
        bgSell: 'rgba(255, 107, 138, 0.06)',
        borderBuy: '#22c55e',
        borderSell: '#ff6b8a',
        levelBuy: '#2a5b9a',
        levelSell: '#a84060',
        pocBuy: '#4da3ff',
        pocSell: '#ff6b8a',
        wickBuy: '#16a34a',
        wickSell: '#8a3d5a',
        textAsk: '#4da3ff',
        textBid: '#ff6b8a',
        textCenter: '#dddddd',
        poc: '#ffcc00',
        markerEc: '#ffcc00',
        markerAc: '#888899',
        markerEv: '#ffcc00',
        markerAv: '#888899',
        markerPc: '#00dd88',
        markerRc: '#448866',
        markerPv: '#dd4466',
        markerRv: '#884444',
        markerExTopo: '#ff8800',
        markerExFundo: '#00cc66',
        entryBuy: '#4da3ff',
        entrySell: '#ff6b8a',
        tpLine: '#4ddb9a',
        slLine: '#ff6b8a',
        entryText: '#ffffff',
        win: '#4ddb9a',
        loss: '#ff6b8a',
        deltaBuy: '#4da3ff',
        deltaSell: '#ff6b8a',
        volAsk: '#4da3ff',
        volBid: '#ff6b8a',
        barBg: '#0a1628',
        timeBarBg: '#e8eef7',
        timeBarText: '#1a2332',
        timeBarBorder: '#a8b5c8',
    };

    const Viewer = {
        lesson: null,
        canvas: null,
        ctx: null,
        dpr: 1,
        currentIdx: -1,
        viewCount: 22,
        viewCountMin: 6,
        viewCountMax: 80,
        viewStart: 0,
        zoomY: 1.0,
        zoomYMin: 0.3,
        zoomYMax: 80.0,
        zoomX: 1.0,
        zoomXMin: 0.4,
        zoomXMax: 2.5,
        panY: 0,
        selectedIdx: null,
        exerciseMode: false,
        exerciseSelected: [],
        exerciseUsed: [],
        exerciseMarkerFilter: null,
        minimapVisible: false,
        crosshairVisible: false,
        anchorH: true,      // default: ancora horizontal ligada (auto-scroll)
        anchorV: false,     // default: ancora vertical desligada
        _mouseX: null,
        _mouseY: null,
        // Pulse highlight: usado pelo quiz pra destacar o cluster revelado
        // depois que o aluno responde (verde = acerto, vermelho = erro)
        pulseHighlight: null,  // { idx, color, startedAt, durationMs }
        _pulseRafId: null,
        layout: {},
        _clusterBounds: [],
        _drag: null,
        _recentlyDragged: false,
        _hoverRegion: null,
        _lastPriceRange: null,
        onClusterClick: null,

        init(lesson) {
            this.lesson = lesson;
            this.formationMode = lesson && lesson.mode === 'formation';
            this.exerciseMode = lesson && lesson.mode === 'exercise';
            this.canvas = document.getElementById(CANVAS_ID);
            this.ctx = this.canvas.getContext('2d');
            this.dpr = window.devicePixelRatio || 1;
            this.currentIdx = -1;
            this.viewStart = 0;
            this.zoomY = 1.0;
            this.zoomX = 1.0;
            this.panY = 0;
            this.selectedIdx = null;
            this.exerciseSelected = [];
            this._bindEvents();
            this.resize();
        },

        loadExerciseClusters(clusters, markerFilter) {
            this.lesson.clusters = clusters;
            this.exerciseSelected = [];
            this.exerciseUsed = [];
            this.exerciseMarkerFilter = markerFilter || null;
            this.currentIdx = clusters.length - 1;
            this.viewStart = 0;
            this._basePriceRange = null;
            this._cachedDayIds = null;
            this.panY = 0;
            this.draw();
        },

        addExerciseSelection(idx) {
            if (this.exerciseSelected.indexOf(idx) >= 0) return;
            this.exerciseSelected.push(idx);
            this.draw();
        },

        clearExerciseSelection() {
            this.exerciseSelected = [];
            this.draw();
        },

        addExerciseUsed(indices) {
            for (const i of indices) {
                if (this.exerciseUsed.indexOf(i) < 0) {
                    this.exerciseUsed.push(i);
                }
            }
            this.draw();
        },

        isExerciseUsed(idx) {
            return this.exerciseUsed.indexOf(idx) >= 0;
        },

        getStepCount() {
            if (this.formationMode) {
                return (this.lesson.steps || []).length;
            }
            return (this.lesson.clusters || []).length;
        },

        _bindEvents() {
            window.addEventListener('resize', () => this.resize());
            this._bindFullscreen();
            this._bindMinimapToggle();
            this._bindCrosshairToggle();
            this._bindAnchorToggles();
            // ResizeObserver no canvas-wrap pra pegar mudancas de layout
            // (player-bar escondida, sidebar populando, etc) que window.resize
            // nao captura.
            try {
                const wrap = this.canvas.parentElement;
                if (wrap && typeof ResizeObserver !== 'undefined') {
                    const ro = new ResizeObserver(() => this.resize());
                    ro.observe(wrap);
                }
            } catch (_e) {}
            this.canvas.addEventListener('click', (e) => this._handleClick(e));
            this.canvas.addEventListener('dblclick', () => this._resetZoom());
            this.canvas.addEventListener('mousedown', (e) => this._onMouseDown(e));
            this.canvas.addEventListener('mousemove', (e) => this._onMouseMove(e));
            this.canvas.addEventListener('mouseleave', () => {
                this._mouseX = null;
                this._mouseY = null;
                if (this.crosshairVisible) this.draw();
            });
            window.addEventListener('mouseup', () => this._onMouseUp());
            this.canvas.addEventListener('wheel', (e) => {
                e.preventDefault();
                if (e.shiftKey) {
                    if (this.formationMode) {
                        const f = e.deltaY > 0 ? 0.94 : 1.06;
                        this._setZoomX(this.zoomX * f);
                    } else {
                        const d = e.deltaY > 0 ? 2 : -2;
                        this._setViewCount(this.viewCount + d);
                    }
                } else if (e.ctrlKey || e.metaKey) {
                    const f = e.deltaY > 0 ? 0.92 : 1.08;
                    this._setZoomY(this.zoomY * f);
                } else if (this.formationMode) {
                    const f = e.deltaY > 0 ? 0.94 : 1.06;
                    this._setZoomY(this.zoomY * f);
                } else {
                    const step = e.deltaY > 0 ? 2 : -2;
                    this.viewStart = Math.max(0, Math.min(
                        this.lesson.clusters.length - this.viewCount,
                        this.viewStart + step));
                    this.draw();
                }
            }, { passive: false });
        },

        _getRegion(mx, my) {
            const l = this.layout;
            if (!l.w) return null;
            if (this.formationMode) {
                if (mx > l.w - 56) return 'zoomY';
                if (my > l.h - 36) return 'zoomX';
                return 'chart';
            }
            // Minimap tem prioridade no topo
            if (this._minimapHitTest(mx, my)) return 'minimap';
            if (mx > l.w - l.rightPad) return 'zoomY';
            if (l.timeBarTop != null && my >= l.timeBarTop && my < l.timeBarTop + l.timeBarH) return 'zoomX';
            return 'chart';
        },

        _onMouseDown(e) {
            if (e.button !== 0) return;
            this._recentlyDragged = false;
            const rect = this.canvas.getBoundingClientRect();
            const mx = e.clientX - rect.left;
            const my = e.clientY - rect.top;
            const region = this._getRegion(mx, my);
            if (region === 'minimap') {
                // Click+drag no minimap: navega X e Y
                const upd = this._minimapXYToView(mx, my);
                if (upd) {
                    this.viewStart = upd.viewStart;
                    this.panY = upd.panY;
                }
                this._drag = { region: 'minimap', moved: true };
                this.draw();
                return;
            }
            if (region === 'zoomY' || region === 'zoomX') {
                this._drag = {
                    region, x0: mx, y0: my,
                    zoomY0: this.zoomY, zoomX0: this.zoomX,
                    viewCount0: this.viewCount,
                    moved: false
                };
            } else if (region === 'chart' && !this.formationMode) {
                this._drag = {
                    region: 'pan', x0: mx, y0: my,
                    viewStart0: this.viewStart, panY0: this.panY,
                    moved: false
                };
            }
        },

        toggleCrosshair(forceVal) {
            if (typeof forceVal === 'boolean') {
                this.crosshairVisible = forceVal;
            } else {
                this.crosshairVisible = !this.crosshairVisible;
            }
            this.draw();
            const btn = document.getElementById('btn-crosshair');
            if (btn) btn.classList.toggle('active', this.crosshairVisible);
        },

        _onMouseMove(e) {
            const rect = this.canvas.getBoundingClientRect();
            const mx = e.clientX - rect.left;
            const my = e.clientY - rect.top;
            // Crosshair tracking: sempre atualiza, redesenha so se ativo
            this._mouseX = mx;
            this._mouseY = my;
            if (this.crosshairVisible) this.draw();
            if (this._drag) {
                const dx = mx - this._drag.x0;
                const dy = my - this._drag.y0;
                if (!this._drag.moved && Math.hypot(dx, dy) > 3) {
                    this._drag.moved = true;
                    if (this._drag.region === 'pan') this.canvas.style.cursor = 'grabbing';
                }
                if (this._drag.region === 'zoomY') {
                    const factor = Math.exp((this._drag.y0 - my) / 120);
                    this._setZoomY(this._drag.zoomY0 * factor);
                } else if (this._drag.region === 'zoomX') {
                    if (this.formationMode) {
                        const f = Math.exp(dx / 180);
                        this._setZoomX(this._drag.zoomX0 * f);
                    } else {
                        this._setViewCount(this._drag.viewCount0 + Math.round(dx / 14));
                    }
                } else if (this._drag.region === 'pan' && this._drag.moved) {
                    const total = this.lesson.clusters.length;
                    const barW = this.layout.chartW / this.viewCount;
                    const maxStart = Math.max(0, total - this.viewCount);
                    this.viewStart = Math.max(0, Math.min(maxStart,
                        Math.round(this._drag.viewStart0 - dx / barW)));
                    if (this._lastPriceRange && this.layout.chartH) {
                        const rng = this._lastPriceRange[1] - this._lastPriceRange[0];
                        this.panY = this._drag.panY0 + dy * rng / this.layout.chartH;
                    }
                    this.draw();
                } else if (this._drag.region === 'minimap') {
                    const upd = this._minimapXYToView(mx, my);
                    if (upd) {
                        this.viewStart = upd.viewStart;
                        this.panY = upd.panY;
                    }
                    this.draw();
                }
                return;
            }
            const region = this._getRegion(mx, my);
            if (region !== this._hoverRegion) {
                this._hoverRegion = region;
                this.canvas.style.cursor =
                    region === 'zoomY' ? 'ns-resize'
                    : region === 'zoomX' ? 'ew-resize'
                    : region === 'minimap' ? 'pointer'
                    : region === 'chart' ? 'grab'
                    : 'default';
            }
        },

        _onMouseUp() {
            if (this._drag) {
                this._recentlyDragged = !!this._drag.moved;
                this._drag = null;
                this._hoverRegion = null;
            }
        },

        _setZoomY(v) {
            this.zoomY = Math.max(this.zoomYMin, Math.min(this.zoomYMax, v));
            this.draw();
        },

        _setViewCount(v) {
            v = Math.round(v);
            this.viewCount = Math.max(this.viewCountMin,
                Math.min(this.viewCountMax, v));
            this.viewStart = Math.max(0, Math.min(
                Math.max(0, this.lesson.clusters.length - this.viewCount),
                this.viewStart));
            this.draw();
        },

        _setZoomX(v) {
            this.zoomX = Math.max(this.zoomXMin, Math.min(this.zoomXMax, v));
            this.draw();
        },

        _resetZoom() {
            this.zoomY = 1.0;
            this.zoomX = 1.0;
            this.viewCount = 22;
            this.panY = 0;
            this._basePriceRange = null;
            if (!this.formationMode) this._autoScroll();
            this.draw();
        },

        _handleClick(e) {
            if (this._recentlyDragged) { this._recentlyDragged = false; return; }
            const rect = this.canvas.getBoundingClientRect();
            const mx = e.clientX - rect.left;
            const my = e.clientY - rect.top;
            if (this._getRegion(mx, my) !== 'chart') return;
            for (const b of this._clusterBounds) {
                if (mx >= b.x && mx < b.x + b.w && my >= b.y && my < b.y + b.h) {
                    this.selectedIdx = b.idx;
                    this.draw();
                    if (this.onClusterClick) this.onClusterClick(b.idx);
                    return;
                }
            }
        },

        resize() {
            if (!this.canvas) return;
            const r = this.canvas.getBoundingClientRect();
            this.canvas.width = Math.max(1, Math.floor(r.width * this.dpr));
            this.canvas.height = Math.max(1, Math.floor(r.height * this.dpr));
            this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
            this.draw();
        },

        _bindMinimapToggle() {
            const btn = document.getElementById('btn-minimap');
            if (!btn) return;
            btn.addEventListener('click', () => this.toggleMinimap());
        },

        _bindCrosshairToggle() {
            const btn = document.getElementById('btn-crosshair');
            if (!btn) return;
            btn.addEventListener('click', () => this.toggleCrosshair());
        },

        _bindAnchorToggles() {
            const bh = document.getElementById('btn-anchor-h');
            if (bh) {
                bh.classList.toggle('active', this.anchorH);
                bh.addEventListener('click', () => this.toggleAnchorH());
            }
            const bv = document.getElementById('btn-anchor-v');
            if (bv) {
                bv.classList.toggle('active', this.anchorV);
                bv.addEventListener('click', () => this.toggleAnchorV());
            }
        },

        toggleAnchorH(forceVal) {
            if (typeof forceVal === 'boolean') this.anchorH = forceVal;
            else this.anchorH = !this.anchorH;
            const btn = document.getElementById('btn-anchor-h');
            if (btn) btn.classList.toggle('active', this.anchorH);
        },

        toggleAnchorV(forceVal) {
            if (typeof forceVal === 'boolean') this.anchorV = forceVal;
            else this.anchorV = !this.anchorV;
            const btn = document.getElementById('btn-anchor-v');
            if (btn) btn.classList.toggle('active', this.anchorV);
        },

        // Destaca um cluster por durationMs com um contorno pulsante da cor.
        // Usado pelo quiz pra revelar o cluster-resposta apos o aluno responder.
        startPulseHighlight(clusterIdx, color, durationMs) {
            this.pulseHighlight = {
                idx: clusterIdx,
                color: color || '#4ddb9a',
                startedAt: performance.now(),
                durationMs: durationMs || 3200,
            };
            if (this._pulseRafId) cancelAnimationFrame(this._pulseRafId);
            const loop = () => {
                if (!this.pulseHighlight) return;
                const elapsed = performance.now() - this.pulseHighlight.startedAt;
                if (elapsed >= this.pulseHighlight.durationMs) {
                    this.pulseHighlight = null;
                    this._pulseRafId = null;
                    this.draw();
                    return;
                }
                this.draw();
                this._pulseRafId = requestAnimationFrame(loop);
            };
            this._pulseRafId = requestAnimationFrame(loop);
        },

        stopPulseHighlight() {
            this.pulseHighlight = null;
            if (this._pulseRafId) {
                cancelAnimationFrame(this._pulseRafId);
                this._pulseRafId = null;
            }
        },

        _bindFullscreen() {
            const btn = document.getElementById('btn-fullscreen');
            if (!btn) return;
            const enterIcon = btn.querySelector('.fs-icon-enter');
            const exitIcon = btn.querySelector('.fs-icon-exit');
            const updateIcons = () => {
                const isFs = document.body.classList.contains('fullscreen-mode')
                    || document.querySelector('.viewer-page.fullscreen');
                if (enterIcon) enterIcon.style.display = isFs ? 'none' : '';
                if (exitIcon) exitIcon.style.display = isFs ? '' : 'none';
                btn.title = isFs
                    ? 'Sair da tela cheia (ESC)'
                    : 'Expandir grafico (tela cheia)';
            };
            // Ao entrar/sair do fullscreen queremos mostrar MAIS clusters
            // na tela (nao escalar cada um). Calcula razao de largura nova
            // / antiga e multiplica viewCount. Ao sair, restaura viewCount
            // de antes do fullscreen.
            const applyFsViewCount = (entering, oldW) => {
                const newW = this.layout.w || oldW;
                if (!oldW || !newW) return;
                if (entering) {
                    this._preFsViewCount = this.viewCount;
                    const ratio = newW / oldW;
                    if (ratio > 1) {
                        this._setViewCount(Math.round(this.viewCount * ratio));
                    }
                } else if (this._preFsViewCount != null) {
                    this._setViewCount(this._preFsViewCount);
                    this._preFsViewCount = null;
                }
                this.draw();
            };
            const toggle = () => {
                const page = document.querySelector('.viewer-page');
                if (!page) return;
                const oldW = this.layout.w || 1;
                const willEnter = !page.classList.contains('fullscreen');
                page.classList.toggle('fullscreen');
                updateIcons();
                // Re-resize apos transicao do layout e ajusta viewCount
                requestAnimationFrame(() => {
                    this.resize();
                    applyFsViewCount(willEnter, oldW);
                });
            };
            btn.addEventListener('click', toggle);
            // ESC pra sair (so quando esta em fullscreen)
            document.addEventListener('keydown', (e) => {
                if (e.key === 'Escape') {
                    const page = document.querySelector('.viewer-page');
                    if (page && page.classList.contains('fullscreen')) {
                        const oldW = this.layout.w || 1;
                        page.classList.remove('fullscreen');
                        updateIcons();
                        requestAnimationFrame(() => {
                            this.resize();
                            applyFsViewCount(false, oldW);
                        });
                    }
                }
            });
            updateIcons();
        },

        setCurrentIdx(idx) {
            const n = this.formationMode
                ? (this.lesson.steps || []).length
                : (this.lesson.clusters || []).length;
            this.currentIdx = Math.max(-1, Math.min(n - 1, idx));
            if (!this.formationMode) this._autoScroll();
            this.draw();
        },

        _autoScroll() {
            if (this.currentIdx < 0) return;
            const margin = 3;
            const end = this.viewStart + this.viewCount - margin;
            if (this.currentIdx >= end) {
                this.viewStart = this.currentIdx - this.viewCount + margin + 1;
            } else if (this.currentIdx < this.viewStart + 1) {
                this.viewStart = Math.max(0, this.currentIdx - 1);
            }
            this.viewStart = Math.max(0, Math.min(
                this.lesson.clusters.length - this.viewCount, this.viewStart));
        },

        getCluster(idx) {
            if (!this.lesson || idx < 0 || idx >= this.lesson.clusters.length) return null;
            return this.lesson.clusters[idx];
        },

        draw() {
            if (!this.lesson || !this.canvas) return;
            if (this.formationMode) return this._drawFormation();
            const ctx = this.ctx;
            const w = this.canvas.clientWidth;
            const h = this.canvas.clientHeight;
            this._clusterBounds = [];

            ctx.fillStyle = COLORS.bg;
            ctx.fillRect(0, 0, w, h);

            const leftPad = 12, rightPad = 64;
            const topPad = 16;  // sem reservar espaco do minimap (e flutuante)
            // Layout Oraculo: delta 45 + gap 3 + vol 45 + gap 2 + dayId 14
            // + gap 2 + timebar 40
            const deltaH = 45, volH = 45, dayIdH = 14, timeBarH = 40;
            const bottomH = deltaH + volH + dayIdH + timeBarH + 7;
            const chartW = w - leftPad - rightPad;
            const chartH = h - topPad - bottomH;
            const timeBarTop = h - timeBarH;
            this.layout = {
                leftPad, rightPad, topPad, bottomH, chartW, chartH, w, h,
                deltaH, volH, dayIdH, timeBarH, timeBarTop,
            };

            const visible = this._visibleClusters();
            if (visible.length === 0) {
                this._drawPlaceholder(w, h);
                return;
            }
            const [pLo, pHi] = this._priceRange(visible);
            const priceToY = (p) => topPad + (pHi - p) / (pHi - pLo) * chartH;
            const barW = chartW / this.viewCount;

            this._drawPriceAxis(pLo, pHi, priceToY, w - rightPad, topPad, chartH);

            const revealedCount = Math.max(0,
                this.currentIdx - this.viewStart + 1);
            const maxVolAll = visible.reduce((m, c) =>
                Math.max(m, (c.ask || 0) + (c.bid || 0)), 1);

            visible.forEach((cl, i) => {
                const x = leftPad + i * barW;
                const revealed = cl.idx <= this.currentIdx;
                if (!revealed) return;
                this._drawCluster(cl, x, barW, priceToY);
                this._clusterBounds.push({
                    idx: cl.idx, x, y: priceToY(cl.high) - 4,
                    w: barW, h: priceToY(cl.low) - priceToY(cl.high) + 8
                });
            });

            // Markers: escondidos no modo exercicio (aluno nao deve ter dicas)
            if (!this.exerciseMode) {
                visible.forEach((cl, i) => {
                    const revealed = cl.idx <= this.currentIdx;
                    if (!revealed) return;
                    const x = leftPad + i * barW;
                    this._drawMarkers(cl, x, barW, priceToY);
                });
            }

            this._drawEntries(visible, leftPad, barW, priceToY, chartW);

            this._drawBottom(visible, leftPad, barW, h - bottomH, bottomH, maxVolAll);

            // Mini-mapa no topo (sempre visivel se tem clusters)
            this._drawMinimap(leftPad, chartW);

            if (this.selectedIdx != null) {
                this._highlightSelected(visible, leftPad, barW, priceToY);
            }

            if (this.exerciseMode && this.exerciseUsed.length > 0) {
                this._overlayExerciseUsed(visible, leftPad, barW, priceToY);
            }

            if (this.exerciseMode && this.exerciseSelected.length > 0) {
                this._highlightExercise(visible, leftPad, barW, priceToY);
            }

            // Crosshair (linha cruzada seguindo o mouse)
            if (this.crosshairVisible
                && this._mouseX != null && this._mouseY != null) {
                this._drawCrosshair(leftPad, topPad, chartW, chartH,
                                    pLo, pHi, priceToY);
            }

            // Pulse highlight (quiz reveal)
            if (this.pulseHighlight) {
                this._drawPulseHighlight(visible, leftPad, barW, priceToY);
            }
        },

        _drawPulseHighlight(visible, leftPad, barW, priceToY) {
            const ph = this.pulseHighlight;
            const idxInVisible = visible.findIndex(c => c && c.idx === ph.idx);
            if (idxInVisible < 0) return;
            const cl = visible[idxInVisible];
            if (!cl || cl.high == null || cl.low == null) return;
            const elapsed = performance.now() - ph.startedAt;
            // Pulso sine: alpha varia de 0.35 a 1.0 em ondas de ~500ms
            const pulse = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(elapsed / 500 * Math.PI * 2));
            const ctx = this.ctx;
            ctx.save();
            const x = leftPad + idxInVisible * barW;
            const yH = priceToY(cl.high);
            const yL = priceToY(cl.low);
            const pad = 3;
            ctx.strokeStyle = ph.color;
            ctx.globalAlpha = pulse;
            ctx.lineWidth = 4;
            ctx.shadowColor = ph.color;
            ctx.shadowBlur = 12 * pulse;
            ctx.strokeRect(x - pad, yH - pad - 6, barW + pad * 2,
                           yL - yH + pad * 2 + 12);
            ctx.restore();
        },

        _drawCrosshair(leftPad, topPad, chartW, chartH, pLo, pHi, priceToY) {
            const ctx = this.ctx;
            const mx = this._mouseX;
            const my = this._mouseY;
            const h = this.layout.h;
            const w = this.layout.w;
            // So desenha se o cursor estiver dentro da area util do grafico
            // (nao sobre barras de volume/tempo nem fora das margens)
            if (mx < leftPad || mx > leftPad + chartW) return;
            if (my < topPad || my > topPad + chartH) return;
            ctx.save();
            ctx.strokeStyle = 'rgba(255, 204, 0, 0.6)';
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 4]);
            // Linha vertical
            ctx.beginPath();
            ctx.moveTo(Math.round(mx) + 0.5, topPad);
            ctx.lineTo(Math.round(mx) + 0.5, topPad + chartH);
            ctx.stroke();
            // Linha horizontal
            ctx.beginPath();
            ctx.moveTo(leftPad, Math.round(my) + 0.5);
            ctx.lineTo(leftPad + chartW, Math.round(my) + 0.5);
            ctx.stroke();
            ctx.setLineDash([]);
            // Label do preco no eixo direito
            const price = pHi - (my - topPad) / chartH * (pHi - pLo);
            const priceStr = price.toFixed(2);
            ctx.font = 'bold 11px Consolas, monospace';
            const txtW = ctx.measureText(priceStr).width + 10;
            ctx.fillStyle = 'rgba(255, 204, 0, 0.92)';
            ctx.fillRect(leftPad + chartW + 1, my - 9, txtW, 18);
            ctx.fillStyle = '#000';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(priceStr, leftPad + chartW + 6, my);
            ctx.restore();
        },

        _drawMinimap(_leftPad, _chartW) {
            this._minimapBounds = null;
            if (!this.minimapVisible) return;
            const ctx = this.ctx;
            const all = this.lesson.clusters || [];
            const n = all.length;
            if (n === 0) return;
            // Posicao flutuante no canto superior esquerdo
            const w = this.layout.w;
            const mapW = 280;
            const mapH = 110;
            const x0 = 12;
            const y0 = 12;
            // Range global de preco
            let lo = Infinity, hi = -Infinity;
            for (const c of all) {
                if (c.low < lo) lo = c.low;
                if (c.high > hi) hi = c.high;
            }
            if (!isFinite(lo) || !isFinite(hi) || hi <= lo) return;
            const span = hi - lo;
            // Background com blur visual
            ctx.fillStyle = 'rgba(10, 22, 40, 0.93)';
            ctx.fillRect(x0, y0, mapW, mapH);
            ctx.strokeStyle = '#1e2d45';
            ctx.lineWidth = 1;
            ctx.strokeRect(x0 + 0.5, y0 + 0.5, mapW - 1, mapH - 1);
            // Header
            ctx.fillStyle = '#88ccff';
            ctx.font = 'bold 9px Consolas, monospace';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'top';
            ctx.fillText('MINI MAPA DO DIA', x0 + 6, y0 + 4);
            ctx.fillStyle = '#666';
            ctx.font = '8px Consolas, monospace';
            ctx.fillText(`${n} clusters`, x0 + mapW - 60, y0 + 4);
            // Area de plot
            const innerPad = 6;
            const plotX = x0 + innerPad;
            const plotY = y0 + 18;
            const plotW = mapW - innerPad * 2;
            const plotH = mapH - innerPad - 18;
            // Plot: cada cluster como linha vertical de low->high colorida
            const colW = plotW / n;
            const yOf = p => plotY + (hi - p) / span * plotH;
            for (let i = 0; i < n; i++) {
                const c = all[i];
                const cx = plotX + (i + 0.5) * colW;
                const yH = yOf(c.high);
                const yL = yOf(c.low);
                ctx.strokeStyle = (c.delta || 0) >= 0
                    ? COLORS.deltaBuy : COLORS.deltaSell;
                ctx.lineWidth = Math.max(0.5, colW * 0.7);
                ctx.beginPath();
                ctx.moveTo(cx, yH);
                ctx.lineTo(cx, yL);
                ctx.stroke();
            }
            // Marca clusters usados (exercise) com risco cinza
            if (this.exerciseMode && this.exerciseUsed.length > 0) {
                ctx.strokeStyle = 'rgba(180, 180, 200, 0.6)';
                ctx.lineWidth = Math.max(1, colW);
                ctx.beginPath();
                for (const u of this.exerciseUsed) {
                    if (u < 0 || u >= n) continue;
                    const ux = plotX + (u + 0.5) * colW;
                    ctx.moveTo(ux, plotY);
                    ctx.lineTo(ux, plotY + 4);
                }
                ctx.stroke();
            }
            // Viewport rectangle: X = viewStart..viewStart+viewCount,
            // Y = price range visivel atual (_lastPriceRange)
            const vpX = plotX + (this.viewStart / n) * plotW;
            const vpW = Math.max(6, (this.viewCount / n) * plotW);
            let vpY = plotY;
            let vpH = plotH;
            if (this._lastPriceRange) {
                const [pLo, pHi] = this._lastPriceRange;
                vpY = yOf(Math.min(hi, pHi));
                const vpBot = yOf(Math.max(lo, pLo));
                vpH = Math.max(8, vpBot - vpY);
            }
            ctx.fillStyle = 'rgba(255, 204, 0, 0.14)';
            ctx.fillRect(vpX, vpY, vpW, vpH);
            ctx.strokeStyle = '#ffcc00';
            ctx.lineWidth = 1.5;
            ctx.strokeRect(vpX + 0.5, vpY + 0.5,
                Math.max(2, vpW - 1), Math.max(2, vpH - 1));
            // Cache pra hit-test e drag
            this._minimapBounds = {
                x0, y0, mapW, mapH, plotX, plotY, plotW, plotH,
                lo, hi, span, n,
                vpX, vpY, vpW, vpH,
            };
        },

        _minimapHitTest(mx, my) {
            const m = this._minimapBounds;
            if (!m) return false;
            return mx >= m.x0 && mx <= m.x0 + m.mapW
                && my >= m.y0 && my <= m.y0 + m.mapH;
        },

        _minimapXYToView(mx, my) {
            // Centraliza o viewport (X e Y) no ponto clicado dentro do plot.
            // Retorna { viewStart, panY } pra aplicar.
            const m = this._minimapBounds;
            if (!m) return null;
            const total = m.n;
            // X -> idx central
            const xRatio = (mx - m.plotX) / m.plotW;
            const centerIdx = Math.round(xRatio * total);
            const newViewStart = Math.max(0, Math.min(
                Math.max(0, total - this.viewCount),
                centerIdx - Math.floor(this.viewCount / 2)));
            // Y -> preco central
            let newPanY = this.panY;
            if (this._basePriceRange) {
                const yRatio = (my - m.plotY) / m.plotH;
                const targetPrice = m.hi - yRatio * m.span;
                newPanY = targetPrice - this._basePriceRange.mid;
            }
            return { viewStart: newViewStart, panY: newPanY };
        },

        toggleMinimap(forceVal) {
            if (typeof forceVal === 'boolean') {
                this.minimapVisible = forceVal;
            } else {
                this.minimapVisible = !this.minimapVisible;
            }
            this.draw();
            const btn = document.getElementById('btn-minimap');
            if (btn) {
                btn.classList.toggle('active', this.minimapVisible);
            }
        },

        _overlayExerciseUsed(visible, leftPad, barW, priceToY) {
            const ctx = this.ctx;
            for (const used of this.exerciseUsed) {
                const i = visible.findIndex(c => c.idx === used);
                if (i < 0) continue;
                const cl = visible[i];
                const x = leftPad + i * barW;
                const yH = priceToY(cl.high);
                const yL = priceToY(cl.low);
                // overlay cinza semi-transparente
                ctx.fillStyle = 'rgba(60, 60, 70, 0.75)';
                ctx.fillRect(x, yH - 4, barW, yL - yH + 8);
                // icone de check
                ctx.fillStyle = '#888';
                ctx.font = 'bold 14px Consolas, monospace';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText('\u2713', x + barW / 2, (yH + yL) / 2);
            }
        },

        _highlightExercise(visible, leftPad, barW, priceToY) {
            const ctx = this.ctx;
            this.exerciseSelected.forEach((idx, order) => {
                const i = visible.findIndex(c => c.idx === idx);
                if (i < 0) return;
                const cl = visible[i];
                const x = leftPad + i * barW;
                const yH = priceToY(cl.high);
                const yL = priceToY(cl.low);
                ctx.strokeStyle = '#ffcc00';
                ctx.lineWidth = 3;
                ctx.setLineDash([]);
                ctx.strokeRect(x - 2, yH - 4, barW + 4, yL - yH + 8);
                ctx.fillStyle = '#ffcc00';
                ctx.font = 'bold 13px Consolas, monospace';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                const label = String(order + 1);
                const cx = x + barW / 2;
                ctx.beginPath();
                ctx.arc(cx, yH - 16, 10, 0, Math.PI * 2);
                ctx.fill();
                ctx.fillStyle = '#000';
                ctx.fillText(label, cx, yH - 16);
            });
        },

        _visibleClusters() {
            const all = this.lesson.clusters || [];
            const end = Math.min(all.length, this.viewStart + this.viewCount);
            return all.slice(this.viewStart, end);
        },

        _computeDayIds(visible) {
            // Retorna array paralelo a visible com o ID do cluster dentro
            // do seu dia (reseta quando a data muda).
            // Precisa calcular de TODOS os clusters do dataset pra saber o
            // contador correto mesmo quando o viewport nao esta no inicio.
            const all = this.lesson.clusters || [];
            if (!all.length) return [];
            if (!this._cachedDayIds || this._cachedDayIdsN !== all.length) {
                const ids = [];
                let prevDay = null;
                let counter = 0;
                for (const c of all) {
                    const day = c.t ? c.t.slice(0, 10) : '';
                    if (day !== prevDay) {
                        counter = 0;
                        prevDay = day;
                    } else {
                        counter += 1;
                    }
                    ids.push(counter);
                }
                this._cachedDayIds = ids;
                this._cachedDayIdsN = all.length;
            }
            const start = this.viewStart;
            return this._cachedDayIds.slice(start, start + visible.length);
        },

        _priceRange(clusters) {
            // Range-base TRAVADO: calculado uma vez com os clusters visiveis
            // iniciais. Pan horizontal NAO recalcula -> clusters mantem o
            // tamanho visual. So e recalculado em:
            //  - reset (_resetZoom, double-click)
            //  - troca de dataset/variante (loadExerciseClusters)
            if (!this._basePriceRange) {
                let lo = Infinity, hi = -Infinity;
                for (const c of clusters) {
                    if (c.low < lo) lo = c.low;
                    if (c.high > hi) hi = c.high;
                }
                if (!isFinite(lo) || !isFinite(hi) || lo === hi) {
                    const mid = isFinite(lo) ? lo : 0;
                    this._basePriceRange = { mid, half: 1 };
                } else {
                    const mid = (lo + hi) / 2;
                    const half = (hi - lo) / 2 * 1.15;
                    this._basePriceRange = { mid, half };
                }
            }
            const { mid, half } = this._basePriceRange;
            const adj = half / this.zoomY;
            const c = mid + this.panY;
            const rng = [c - adj, c + adj];
            this._lastPriceRange = rng;
            return rng;
        },

        _drawPlaceholder(w, h) {
            this.ctx.fillStyle = '#5d6b7f';
            this.ctx.font = '14px -apple-system, Segoe UI, sans-serif';
            this.ctx.textAlign = 'center';
            this.ctx.fillText('Aperte play para comecar', w / 2, h / 2);
        },

        _computeFormationLayout(w, h) {
            const titleH = 36;
            const deltaBarAreaH = 62;
            const volBarAreaH = 62;
            const gapBars = 4;
            const gapBeforeTime = 6;
            const timeBarH = 36;
            const rightPad = 56;
            const topPad = titleH;
            const bottomArea = deltaBarAreaH + gapBars + volBarAreaH
                + gapBeforeTime + timeBarH;
            const chartH = Math.max(120, h - topPad - bottomArea);
            return {
                w, h, topPad, chartH, rightPad,
                deltaBarAreaH, volBarAreaH, gapBars, gapBeforeTime, timeBarH,
                timeBarTop: h - timeBarH,
                chartBottom: topPad + chartH,
            };
        },

        _drawFormation() {
            const ctx = this.ctx;
            const w = this.canvas.clientWidth;
            const h = this.canvas.clientHeight;
            this._clusterBounds = [];

            ctx.fillStyle = COLORS.bg;
            ctx.fillRect(0, 0, w, h);

            this.layout = this._computeFormationLayout(w, h);

            const steps = this.lesson.steps || [];
            const idx = this.currentIdx;

            let currentCluster = null;

            if (idx < 0 || steps.length === 0) {
                ctx.fillStyle = '#5d6b7f';
                ctx.font = '16px -apple-system, Segoe UI, sans-serif';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText('Aperte play para comecar a animacao',
                    w / 2, (h - this.layout.timeBarH) / 2);
            } else {
                const step = steps[idx] || steps[steps.length - 1];
                const stage = step.stage || 'intro';
                if (stage === 'intro' || stage === 'transition' || stage === 'outro') {
                    this._drawFormationText(step, w, h);
                } else {
                    const which = step.cluster;
                    const cluster = this.lesson.formation
                        && this.lesson.formation[which];
                    if (!cluster) {
                        this._drawFormationText(step, w, h);
                    } else {
                        const reveal = new Set(step.reveal || []);
                        this._drawFormationCluster(cluster, reveal, step, w, h);
                        currentCluster = cluster;
                    }
                }
            }

            this._drawFormationTimeBar(currentCluster);
        },

        _drawFormationText(step, w, h) {
            const ctx = this.ctx;
            const cy = (h - this.layout.timeBarH) / 2;
            const title = (step.narration && step.narration.title) || '';
            const body = (step.narration && step.narration.body) || '';
            ctx.fillStyle = COLORS.textCenter;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.font = 'bold 26px -apple-system, Segoe UI, sans-serif';
            this._wrapText(title, w / 2, cy - 30, w * 0.75, 32);
            ctx.fillStyle = '#8a9cb4';
            ctx.font = '15px -apple-system, Segoe UI, sans-serif';
            this._wrapText(body, w / 2, cy + 20, w * 0.65, 22);
        },

        _drawFormationTimeBar(cluster) {
            const ctx = this.ctx;
            const l = this.layout;
            const w = l.w;
            const y0 = l.timeBarTop;
            const h = l.timeBarH;

            ctx.fillStyle = COLORS.timeBarBg;
            ctx.fillRect(0, y0, w, h);
            ctx.strokeStyle = COLORS.timeBarBorder;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(0, y0);
            ctx.lineTo(w, y0);
            ctx.stroke();

            if (cluster && cluster.t) {
                const timePart = cluster.t.slice(11, 16);
                const dateRaw = cluster.t.slice(0, 10);
                const datePart = dateRaw.length === 10
                    ? `${dateRaw.slice(8, 10)}/${dateRaw.slice(5, 7)}/${dateRaw.slice(0, 4)}`
                    : '';
                ctx.fillStyle = COLORS.timeBarText;
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.font = 'bold 12px Consolas, monospace';
                ctx.fillText(timePart, w / 2, y0 + 11);
                ctx.font = '10px Consolas, monospace';
                ctx.fillText(datePart, w / 2, y0 + 26);
            } else {
                ctx.fillStyle = '#8a9cb4';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.font = '10px Consolas, monospace';
                ctx.fillText('arraste aqui = zoom horizontal', w / 2, y0 + h / 2);
            }
        },

        _wrapText(txt, x, y, maxW, lineH) {
            if (!txt) return;
            const ctx = this.ctx;
            const words = txt.split(' ');
            const lines = [];
            let line = '';
            for (const word of words) {
                const test = line ? line + ' ' + word : word;
                if (ctx.measureText(test).width > maxW && line) {
                    lines.push(line);
                    line = word;
                } else {
                    line = test;
                }
            }
            if (line) lines.push(line);
            const total = lines.length * lineH;
            let yy = y - (total / 2) + lineH / 2;
            for (const ln of lines) {
                ctx.fillText(ln, x, yy);
                yy += lineH;
            }
        },

        _drawFormationCluster(cluster, reveal, step, w, h) {
            const ctx = this.ctx;
            const ps = this.lesson.price_step || 0.15;
            const l = this.layout;
            const topPad = l.topPad;
            const chartH = l.chartH;
            const rightPad = l.rightPad;
            const availableW = w - rightPad;

            const baseW = Math.min(360, availableW * 0.38);
            const clusterW = Math.max(140,
                Math.min(availableW * 0.85, baseW * this.zoomX));
            const clusterX = (availableW - clusterW) / 2;

            const range = cluster.high - cluster.low;
            const padR = range * 0.20 + ps;
            const mid = (cluster.high + cluster.low) / 2;
            const halfBase = range / 2 + padR;
            const halfAdj = halfBase / this.zoomY;
            const pLo = mid - halfAdj;
            const pHi = mid + halfAdj;
            const priceToY = p => topPad + (pHi - p) / (pHi - pLo) * chartH;

            const yH = priceToY(cluster.high);
            const yL = priceToY(cluster.low);
            const yO = priceToY(cluster.open);
            const yC = priceToY(cluster.close);
            const isBuy = cluster.close > cluster.open;
            const borderColor = isBuy ? COLORS.borderBuy : COLORS.borderSell;
            const wickColor = isBuy ? COLORS.wickBuy : COLORS.wickSell;

            const labelTop = isBuy ? 'COMPRA' : 'VENDA';
            ctx.fillStyle = borderColor;
            ctx.font = 'bold 18px -apple-system, Segoe UI, sans-serif';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'top';
            ctx.fillText(`CLUSTER DE ${labelTop}`, availableW / 2, 10);

            this._drawFormationPriceAxis(pLo, pHi, priceToY,
                availableW + 6, topPad, chartH);

            const hints = [
                ['open', cluster.open, 'Abertura'],
                ['close', cluster.close, 'Fechamento'],
                ['high', cluster.high, 'Maxima'],
                ['low', cluster.low, 'Minima'],
            ];
            for (const [key, price, label] of hints) {
                if (!reveal.has('hint_' + key)) continue;
                const y = priceToY(price);
                ctx.strokeStyle = '#ffd166';
                ctx.lineWidth = 1;
                ctx.setLineDash([3, 3]);
                ctx.beginPath();
                ctx.moveTo(clusterX - 140, y);
                ctx.lineTo(clusterX, y);
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.fillStyle = '#ffd166';
                ctx.font = 'bold 12px Consolas, monospace';
                ctx.textAlign = 'right';
                ctx.textBaseline = 'middle';
                ctx.fillText(`${label}: ${price.toFixed(2)}`, clusterX - 8, y);
            }

            const bodyTop = Math.min(yO, yC);
            const bodyBot = Math.max(yO, yC);

            if (reveal.has('frame')) {
                ctx.strokeStyle = borderColor;
                ctx.lineWidth = 2;
                ctx.setLineDash([8, 5]);
                ctx.strokeRect(clusterX, bodyTop, clusterW, bodyBot - bodyTop);
                ctx.setLineDash([]);
            }

            if (reveal.has('body')) {
                ctx.fillStyle = isBuy ? COLORS.bgBuy : COLORS.bgSell;
                ctx.fillRect(clusterX, bodyTop, clusterW, bodyBot - bodyTop);
            }

            const levels = cluster.levels || [];
            const maxVol = levels.reduce((m, lv) =>
                Math.max(m, (lv.ask || 0) + (lv.bid || 0)), 1);
            levels.forEach((lv, i) => {
                if (!reveal.has(`level_${i}`) && !reveal.has('levels_all')) return;
                const yTop = priceToY(lv.p + ps * 0.5);
                const yBot = priceToY(lv.p - ps * 0.5);
                const lh = Math.max(6, yBot - yTop);
                const isLvlBuy = (lv.ask || 0) >= (lv.bid || 0);
                const vTot = (lv.ask || 0) + (lv.bid || 0);
                const frac = vTot / maxVol;
                const lwPx = Math.max(30, (clusterW - 8) * frac);
                ctx.fillStyle = isLvlBuy ? COLORS.levelBuy : COLORS.levelSell;
                ctx.fillRect(clusterX + 4, yTop, lwPx, lh);

                if (reveal.has('poc') && cluster.poc != null
                    && Math.abs(lv.p - cluster.poc) < ps * 0.5) {
                    ctx.strokeStyle = isLvlBuy ? COLORS.pocBuy : COLORS.pocSell;
                    ctx.lineWidth = 2.5;
                    ctx.strokeRect(clusterX + 4, yTop, clusterW - 8, lh);
                }

                const txt = vTot >= 1000
                    ? (vTot / 1000).toFixed(1) + 'K'
                    : String(vTot);
                ctx.fillStyle = '#ffffff';
                ctx.font = 'bold 12px Consolas, monospace';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText(txt, clusterX + clusterW / 2, yTop + lh / 2);

                if (reveal.has('level_breakdown') && i === (step.focus_level || 0)) {
                    ctx.font = '11px Consolas, monospace';
                    ctx.fillStyle = COLORS.textBid;
                    ctx.textAlign = 'right';
                    ctx.fillText(
                        `BID ${lv.bid}`, clusterX - 10, yTop + lh / 2);
                    ctx.fillStyle = COLORS.textAsk;
                    ctx.textAlign = 'left';
                    ctx.fillText(
                        `ASK ${lv.ask}`, clusterX + clusterW + 62, yTop + lh / 2);
                }
            });

            if (reveal.has('wick')) {
                const xMid = clusterX + clusterW / 2;
                ctx.strokeStyle = wickColor;
                ctx.lineWidth = 2.5;
                ctx.beginPath();
                if (isBuy) {
                    ctx.moveTo(xMid, yL);
                    ctx.lineTo(xMid, bodyBot);
                } else {
                    ctx.moveTo(xMid, yH);
                    ctx.lineTo(xMid, bodyTop);
                }
                ctx.stroke();
            }

            if (reveal.has('frame_solid')) {
                ctx.strokeStyle = borderColor;
                ctx.lineWidth = 2;
                ctx.setLineDash([]);
                ctx.strokeRect(clusterX, bodyTop, clusterW, bodyBot - bodyTop);
            }

            if (reveal.has('summary')) {
                const delta = cluster.delta || 0;
                const deltaColor = delta >= 0 ? COLORS.deltaBuy : COLORS.deltaSell;
                ctx.font = 'bold 15px Consolas, monospace';
                ctx.textAlign = 'left';
                ctx.textBaseline = 'top';
                const lines = [
                    [`Delta: ${delta >= 0 ? '+' : ''}${delta}`, deltaColor],
                    [`Ask total: ${cluster.ask}`, COLORS.textAsk],
                    [`Bid total: ${cluster.bid}`, COLORS.textBid],
                    [`POC: ${cluster.poc != null ? cluster.poc.toFixed(2) : '-'}`,
                     COLORS.textCenter],
                ];
                lines.forEach(([ln, color], i) => {
                    ctx.fillStyle = color;
                    ctx.fillText(ln, 20, 60 + i * 22);
                });
            }

            const barsTop = l.chartBottom;
            const deltaAreaH = l.deltaBarAreaH;
            const volAreaH = l.volBarAreaH;
            const volTop = barsTop + deltaAreaH + l.gapBars;
            this._formationBounds = {
                clusterX, clusterW,
                bodyTop, bodyBot, yH, yL, yO, yC,
                priceToY, cluster,
                deltaBar: null, volumeBars: null,
            };
            if (reveal.has('delta_bar')) {
                this._formationBounds.deltaBar = this._drawFormationDeltaBarVert(
                    cluster, clusterX, clusterW, barsTop, deltaAreaH);
            }
            if (reveal.has('volume_bars')) {
                this._formationBounds.volumeBars = this._drawFormationVolumeBarsVert(
                    cluster, clusterX, clusterW, volTop, volAreaH);
            }

            const arrows = step.arrows || (step.arrow ? [step.arrow] : []);
            for (const a of arrows) {
                this._drawFormationArrow(a, this._formationBounds);
            }
        },

        _drawFormationDeltaBarVert(cluster, cx, cw, y0, areaH) {
            const ctx = this.ctx;
            const delta = cluster.delta || 0;
            const color = delta >= 0 ? COLORS.deltaBuy : COLORS.deltaSell;

            ctx.fillStyle = COLORS.barBg;
            ctx.fillRect(cx, y0, cw, areaH);
            ctx.strokeStyle = COLORS.grid;
            ctx.lineWidth = 1;
            ctx.strokeRect(cx, y0, cw, areaH);

            ctx.fillStyle = COLORS.gridText;
            ctx.font = 'bold 10px Consolas, monospace';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'top';
            ctx.fillText('DELTA', cx + 6, y0 + 4);

            const ref = Math.max(Math.abs(delta), 500);
            const usableH = areaH - 22;
            const barH = Math.max(6, (Math.abs(delta) / ref) * usableH);
            const barW = 48;
            const bx = cx + (cw - barW) / 2;
            const baseY = y0 + areaH - 4;
            const barY = baseY - barH;

            ctx.fillStyle = color;
            ctx.fillRect(bx, barY, barW, barH);

            const txt = Math.abs(delta) >= 1000
                ? (delta >= 0 ? '+' : '-') + (Math.abs(delta) / 1000).toFixed(1) + 'K'
                : (delta >= 0 ? '+' : '') + String(delta);
            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 13px Consolas, monospace';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(txt, bx + barW / 2, barY + barH / 2);

            return { x: bx, y: barY, w: barW, h: barH,
                     areaX: cx, areaY: y0, areaW: cw, areaH };
        },

        _drawFormationVolumeBarsVert(cluster, cx, cw, y0, areaH) {
            const ctx = this.ctx;
            const ask = cluster.ask || 0;
            const bid = cluster.bid || 0;

            ctx.fillStyle = COLORS.barBg;
            ctx.fillRect(cx, y0, cw, areaH);
            ctx.strokeStyle = COLORS.grid;
            ctx.lineWidth = 1;
            ctx.strokeRect(cx, y0, cw, areaH);

            ctx.fillStyle = COLORS.gridText;
            ctx.font = 'bold 10px Consolas, monospace';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'top';
            ctx.fillText('VOLUME', cx + 6, y0 + 4);

            const max = Math.max(ask, bid, 1);
            const usableH = areaH - 30;
            const barW = 50;
            const gap = 0;
            const totalW = barW * 2 + gap;
            const startX = cx + (cw - totalW) / 2;
            const baseY = y0 + areaH - 4;

            const askH = Math.max(6, (ask / max) * usableH);
            const askY = baseY - askH;
            ctx.fillStyle = COLORS.volAsk;
            ctx.fillRect(startX, askY, barW, askH);

            const bidH = Math.max(6, (bid / max) * usableH);
            const bidY = baseY - bidH;
            const bidX = startX + barW + gap;
            ctx.fillStyle = COLORS.volBid;
            ctx.fillRect(bidX, bidY, barW, bidH);

            ctx.fillStyle = '#ffffff';
            ctx.font = 'bold 11px Consolas, monospace';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            const askTxt = ask >= 1000 ? (ask / 1000).toFixed(1) + 'K' : String(ask);
            const bidTxt = bid >= 1000 ? (bid / 1000).toFixed(1) + 'K' : String(bid);
            ctx.fillText(askTxt, startX + barW / 2, askY + askH / 2);
            ctx.fillText(bidTxt, bidX + barW / 2, bidY + bidH / 2);

            ctx.font = '10px Consolas, monospace';
            ctx.fillStyle = COLORS.textAsk;
            ctx.textBaseline = 'top';
            ctx.fillText('ASK', startX + barW / 2, baseY + 2);
            ctx.fillStyle = COLORS.textBid;
            ctx.fillText('BID', bidX + barW / 2, baseY + 2);

            return {
                x: startX, y: Math.min(askY, bidY),
                w: totalW, h: baseY - Math.min(askY, bidY),
                ask: { x: startX, y: askY, w: barW, h: askH },
                bid: { x: bidX, y: bidY, w: barW, h: bidH },
                areaX: cx, areaY: y0, areaW: cw, areaH,
            };
        },

        _drawFormationArrow(arrow, bounds) {
            if (!arrow || !arrow.target || !bounds) return;
            const target = this._resolveArrowTarget(arrow.target, bounds);
            if (!target) return;
            const ctx = this.ctx;
            const short = arrow.short || '';
            const side = arrow.side || target.side || 'left';
            const color = arrow.color || '#ffd166';

            let startX, startY, endX, endY, labelX, labelAlign;
            if (side === 'left') {
                endX = target.x - 6;
                endY = target.y;
                const len = Math.min(220, Math.max(100, target.x - 12));
                startX = Math.max(12, target.x - len);
                startY = target.y;
                labelX = startX - 6;
                labelAlign = 'right';
            } else {
                endX = target.x + 6;
                endY = target.y;
                const len = Math.min(220,
                    Math.max(100, (bounds.cluster ? 260 : 160)));
                startX = Math.min(this.layout.w - 12, target.x + len);
                startY = target.y;
                labelX = startX + 6;
                labelAlign = 'left';
            }

            ctx.strokeStyle = color;
            ctx.lineWidth = 2;
            ctx.setLineDash([]);
            ctx.beginPath();
            ctx.moveTo(startX, startY);
            ctx.lineTo(endX, endY);
            ctx.stroke();

            ctx.fillStyle = color;
            ctx.beginPath();
            const ah = 10;
            if (side === 'left') {
                ctx.moveTo(target.x, target.y);
                ctx.lineTo(target.x - ah, target.y - 5);
                ctx.lineTo(target.x - ah, target.y + 5);
            } else {
                ctx.moveTo(target.x, target.y);
                ctx.lineTo(target.x + ah, target.y - 5);
                ctx.lineTo(target.x + ah, target.y + 5);
            }
            ctx.closePath();
            ctx.fill();

            ctx.fillStyle = color;
            ctx.font = 'bold 12px -apple-system, Segoe UI, sans-serif';
            ctx.textAlign = labelAlign;
            ctx.textBaseline = 'middle';
            const words = short.split(' ');
            const maxLen = 22;
            const lines = [];
            let line = '';
            for (const wd of words) {
                const test = line ? line + ' ' + wd : wd;
                if (test.length > maxLen && line) {
                    lines.push(line);
                    line = wd;
                } else line = test;
            }
            if (line) lines.push(line);
            const total = lines.length * 16;
            let yy = startY - total / 2 + 8;
            for (const ln of lines) {
                ctx.fillText(ln, labelX, yy);
                yy += 16;
            }
        },

        _resolveArrowTarget(target, b) {
            const cx = b.clusterX;
            const cw = b.clusterW;
            const cxRight = cx + cw;
            const midX = cx + cw / 2;
            switch (target) {
                case 'high': return { x: midX, y: b.yH, side: 'left' };
                case 'low':  return { x: midX, y: b.yL, side: 'left' };
                case 'open': return { x: cxRight + 2, y: b.yO, side: 'right' };
                case 'close':return { x: cxRight + 2, y: b.yC, side: 'right' };
                case 'wick_top': {
                    const top = (b.yH + b.bodyTop) / 2;
                    return { x: midX, y: top, side: 'left' };
                }
                case 'wick_bottom': {
                    const bot = (b.yL + b.bodyBot) / 2;
                    return { x: midX, y: bot, side: 'left' };
                }
                case 'body': return { x: cx + 4, y: (b.yO + b.yC) / 2, side: 'left' };
                case 'poc': {
                    if (b.cluster.poc == null) return null;
                    return { x: cx + 4, y: b.priceToY(b.cluster.poc), side: 'left' };
                }
                case 'frame': return { x: cx + 4, y: b.bodyTop + 10, side: 'left' };
                case 'delta_bar': {
                    const d = b.deltaBar; if (!d) return null;
                    return { x: d.x, y: d.y + d.h / 2, side: 'left' };
                }
                case 'volume_ask': {
                    const v = b.volumeBars; if (!v || !v.ask) return null;
                    return { x: v.ask.x, y: v.ask.y + v.ask.h / 2, side: 'left' };
                }
                case 'volume_bid': {
                    const v = b.volumeBars; if (!v || !v.bid) return null;
                    return { x: v.bid.x + v.bid.w, y: v.bid.y + v.bid.h / 2, side: 'right' };
                }
                case 'volume_bars': {
                    const v = b.volumeBars; if (!v) return null;
                    return { x: v.x, y: v.y + v.h / 2, side: 'left' };
                }
                default:
                    if (target && target.startsWith('level_')) {
                        const idx = parseInt(target.slice(6), 10);
                        const lv = (b.cluster.levels || [])[idx];
                        if (!lv) return null;
                        return { x: cx + 4, y: b.priceToY(lv.p), side: 'left' };
                    }
                    return null;
            }
        },

        _drawFormationPriceAxis(pLo, pHi, priceToY, x0, topPad, chartH) {
            const ctx = this.ctx;
            ctx.strokeStyle = COLORS.grid;
            ctx.fillStyle = COLORS.gridText;
            ctx.font = '11px Consolas, monospace';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            const steps = 6;
            for (let i = 0; i <= steps; i++) {
                const p = pLo + (pHi - pLo) * (i / steps);
                const y = priceToY(p);
                ctx.fillText(p.toFixed(2), x0, y);
            }
        },

        _drawPriceAxis(pLo, pHi, priceToY, x0, topPad, chartH) {
            const ctx = this.ctx;
            ctx.strokeStyle = COLORS.grid;
            ctx.fillStyle = COLORS.gridText;
            ctx.font = '10px Consolas, monospace';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            const steps = 8;
            for (let i = 0; i <= steps; i++) {
                const p = pLo + (pHi - pLo) * (i / steps);
                const y = priceToY(p);
                ctx.beginPath();
                ctx.moveTo(12, y);
                ctx.lineTo(x0, y);
                ctx.stroke();
                ctx.fillText(p.toFixed(2), x0 + 6, y);
            }
        },

        _drawCluster(cl, x, bw, priceToY) {
            const ctx = this.ctx;
            const isBuy = cl.side >= 0;
            const borderColor = isBuy ? COLORS.borderBuy : COLORS.borderSell;
            const bgColor = isBuy ? COLORS.bgBuy : COLORS.bgSell;
            const wickColor = isBuy ? COLORS.wickBuy : COLORS.wickSell;

            const yH = priceToY(cl.high);
            const yL = priceToY(cl.low);
            const yO = priceToY(cl.open);
            const yC = priceToY(cl.close);
            const yBodyTop = Math.min(yO, yC);
            const yBodyBot = Math.max(yO, yC);
            const xMid = x + bw / 2;

            // Espacamento entre clusters: pad de 3px de cada lado
            const pad = Math.min(3, Math.max(1, bw * 0.08));
            // Background so do body (open-close). Pavios ficam fora.
            ctx.fillStyle = bgColor;
            ctx.fillRect(x + pad, yBodyTop, bw - 2 * pad,
                         Math.max(1, yBodyBot - yBodyTop));

            const levels = cl.levels || [];
            if (levels.length > 0) {
                const step = this.lesson.price_step || 0.1;
                const maxVol = levels.reduce((m, lv) =>
                    Math.max(m, (lv.ask || 0) + (lv.bid || 0)), 1);

                for (const lv of levels) {
                    const yTop = priceToY(lv.p + step * 0.5);
                    const yBot = priceToY(lv.p - step * 0.5);
                    const lh = Math.max(1, yBot - yTop);
                    const vTot = (lv.ask || 0) + (lv.bid || 0);
                    const wFrac = vTot / maxVol;
                    const lwPx = Math.max(2, (bw - 4) * wFrac);
                    const isLvlBuy = (lv.ask || 0) >= (lv.bid || 0);
                    ctx.fillStyle = isLvlBuy ? COLORS.levelBuy : COLORS.levelSell;
                    ctx.fillRect(x + pad, yTop, Math.max(2, (bw - 2 * pad) * wFrac), lh);

                    if (cl.poc != null && Math.abs(lv.p - cl.poc) < step * 0.5) {
                        ctx.strokeStyle = isLvlBuy ? COLORS.pocBuy : COLORS.pocSell;
                        ctx.lineWidth = 2;
                        ctx.strokeRect(x + pad, yTop, bw - 2 * pad, lh);
                    }

                    if (bw >= 22 && lh >= 9) {
                        const total = (lv.ask || 0) + (lv.bid || 0);
                        const txt = total >= 1000
                            ? (total / 1000).toFixed(1) + 'K'
                            : String(total);
                        ctx.font = 'bold 10px Consolas, monospace';
                        ctx.textBaseline = 'middle';
                        ctx.textAlign = 'center';
                        ctx.fillStyle = COLORS.textCenter;
                        ctx.fillText(txt, x + bw / 2, yTop + lh / 2);
                    }
                }
            }

            // Pavios: desenhados APOS os niveis pra ficarem visiveis.
            // Extendem ALEM do body (acima = high; abaixo = low).
            ctx.strokeStyle = wickColor;
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            // Pavio superior: do high ate o topo do body
            if (yBodyTop - yH > 0.5) {
                ctx.moveTo(xMid, yH);
                ctx.lineTo(xMid, yBodyTop);
            }
            // Pavio inferior: do fundo do body ate o low
            if (yL - yBodyBot > 0.5) {
                ctx.moveTo(xMid, yBodyBot);
                ctx.lineTo(xMid, yL);
            }
            ctx.stroke();

            // Borda: ao redor do BODY (open-close), nao do range total.
            // Pavios ficam fora da borda (convencao de candlestick).
            ctx.strokeStyle = borderColor;
            ctx.lineWidth = 1.5;
            ctx.strokeRect(x + pad, yBodyTop, bw - 2 * pad,
                           Math.max(1, yBodyBot - yBodyTop));
        },

        _drawMarkers(cl, x, bw, priceToY) {
            if (!cl.markers || cl.markers.length === 0) return;
            const ctx = this.ctx;
            ctx.font = 'bold 10px Consolas, monospace';
            ctx.textAlign = 'center';
            const xMid = x + bw / 2;
            let yAbove = priceToY(cl.high) - 8;
            let yBelow = priceToY(cl.low) + 14;

            for (const mItem of cl.markers) {
                const m = typeof mItem === 'string' ? mItem : (mItem.t || '');
                if (typeof mItem === 'object' && mItem.since != null
                    && this.currentIdx < mItem.since) continue;
                if (!m) continue;
                const upper = m.toUpperCase();
                if (this.exerciseMarkerFilter
                    && this.exerciseMarkerFilter.some(f => upper.startsWith(f))) {
                    continue;
                }
                let color = COLORS.textCenter;
                let above = true;
                if (upper.startsWith('EC')) { color = COLORS.markerEc; above = true; }
                else if (upper.startsWith('AC')) { color = COLORS.markerAc; above = true; }
                else if (upper.startsWith('EV')) { color = COLORS.markerEv; above = false; }
                else if (upper.startsWith('AV')) { color = COLORS.markerAv; above = false; }
                else if (upper.startsWith('PC')) { color = COLORS.markerPc; above = true; }
                else if (upper.startsWith('RC')) { color = COLORS.markerRc; above = true; }
                else if (upper.startsWith('PV')) { color = COLORS.markerPv; above = false; }
                else if (upper.startsWith('RV')) { color = COLORS.markerRv; above = false; }
                else if (upper.includes('TOPO')) { color = COLORS.markerExTopo; above = true; }
                else if (upper.includes('FUNDO')) { color = COLORS.markerExFundo; above = false; }

                ctx.fillStyle = color;
                ctx.textBaseline = above ? 'bottom' : 'top';
                const y = above ? yAbove : yBelow;
                ctx.fillText(m, xMid, y);
                if (above) yAbove -= 13;
                else yBelow += 13;
            }
        },

        _drawEntries(visible, leftPad, barW, priceToY, chartW) {
            const entries = this.lesson.entries || [];
            const ctx = this.ctx;
            for (const e of entries) {
                if (e.at_cluster > this.currentIdx) continue;
                const iStart = visible.findIndex(c => c.idx === e.at_cluster);
                if (iStart < 0) continue;
                const xStart = leftPad + iStart * barW + barW / 2;
                const closed = e.closed_at_cluster != null && e.closed_at_cluster <= this.currentIdx;
                let xEnd;
                if (closed) {
                    const iEnd = visible.findIndex(c => c.idx === e.closed_at_cluster);
                    xEnd = iEnd >= 0
                        ? leftPad + iEnd * barW + barW / 2
                        : leftPad + chartW;
                } else {
                    xEnd = leftPad + chartW;
                }

                const yE = priceToY(e.entry);
                const yT = priceToY(e.tp);
                const yS = priceToY(e.sl);
                const isBuy = e.dir === 'BUY';
                const entryColor = isBuy ? COLORS.entryBuy : COLORS.entrySell;

                ctx.strokeStyle = entryColor;
                ctx.lineWidth = 1.2;
                ctx.setLineDash([]);
                ctx.beginPath();
                ctx.moveTo(xStart, yE);
                ctx.lineTo(xEnd, yE);
                ctx.stroke();

                ctx.strokeStyle = COLORS.tpLine;
                ctx.setLineDash([5, 3]);
                ctx.beginPath();
                ctx.moveTo(xStart, yT);
                ctx.lineTo(xEnd, yT);
                ctx.stroke();

                ctx.strokeStyle = COLORS.slLine;
                ctx.beginPath();
                ctx.moveTo(xStart, yS);
                ctx.lineTo(xEnd, yS);
                ctx.stroke();
                ctx.setLineDash([]);

                ctx.fillStyle = entryColor;
                ctx.font = 'bold 11px Consolas, monospace';
                ctx.textAlign = 'left';
                ctx.textBaseline = 'middle';
                ctx.fillText(`${isBuy ? 'B' : 'S'} ${e.entry.toFixed(2)}`,
                    xStart + 4, yE - 8);

                ctx.fillStyle = COLORS.tpLine;
                ctx.font = '10px Consolas, monospace';
                ctx.fillText(`TP ${e.tp.toFixed(2)}`, xStart + 4, yT - 8);
                ctx.fillStyle = COLORS.slLine;
                ctx.fillText(`SL ${e.sl.toFixed(2)}`, xStart + 4, yS + 12);

                if (closed && e.closed_price != null) {
                    const yClose = priceToY(e.closed_price);
                    ctx.fillStyle = e.result === 'WIN' ? COLORS.win : COLORS.loss;
                    ctx.beginPath();
                    ctx.arc(xEnd, yClose, 6, 0, Math.PI * 2);
                    ctx.fill();
                    ctx.strokeStyle = '#fff';
                    ctx.lineWidth = 1.5;
                    ctx.stroke();
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 10px Consolas, monospace';
                    ctx.textAlign = 'left';
                    ctx.fillText(e.result || '', xEnd + 10, yClose);
                }
            }
        },

        _drawBottom(visible, leftPad, barW, y0, h, _maxVolAllIgnored) {
            const ctx = this.ctx;
            const deltaH = this.layout.deltaH;
            const volH = this.layout.volH;
            const dayIdH = this.layout.dayIdH;
            const timeBarH = this.layout.timeBarH;
            const w = this.layout.w;

            // Offsets de cada secao
            const deltaTop = y0;
            const deltaBot = deltaTop + deltaH;
            const volTop = deltaBot + 3;
            const volBot = volTop + volH;
            const dayIdTop = volBot + 2;
            const dayIdBot = dayIdTop + dayIdH;

            // Fundo das 2 areas de barras
            ctx.fillStyle = COLORS.barBg;
            ctx.fillRect(0, deltaTop, w, deltaH);
            ctx.fillRect(0, volTop, w, volH);

            // Percentil 90 pra max (evita outliers achatarem tudo - igual Oraculo)
            const revealed = visible.filter(c => c.idx <= this.currentIdx);
            const deltas = revealed.map(c => Math.abs(c.delta || 0))
                .sort((a, b) => a - b);
            const vols = revealed.map(c =>
                Math.max(c.ask || 0, c.bid || 0)).sort((a, b) => a - b);
            let maxDelta = 1, maxVol = 1;
            if (deltas.length >= 10) {
                const pi = Math.floor(deltas.length * 0.9);
                maxDelta = deltas[pi] || 1;
                maxVol = vols[pi] || 1;
            } else if (deltas.length > 0) {
                maxDelta = deltas[deltas.length - 1] || 1;
                maxVol = vols[vols.length - 1] || 1;
            }
            if (maxDelta < 1) maxDelta = 1;
            if (maxVol < 1) maxVol = 1;

            // Day IDs por data (reseta a cada dia diferente)
            const dayIds = this._computeDayIds(visible);

            const bwv = barW * 0.4;   // half-width das barras

            revealed.forEach(cl => {
                const i = visible.indexOf(cl);
                if (i < 0) return;
                const x = leftPad + i * barW;
                const xMid = x + barW / 2;
                const dv = cl.delta || 0;
                const ask = cl.ask || 0;
                const bid = cl.bid || 0;

                // DELTA bar: cresce de baixo pra cima, centrada em xMid
                const dRatio = Math.min(1.0, Math.abs(dv) / maxDelta);
                const dH2 = Math.max(4, deltaH * dRatio);
                const dTop = deltaBot - dH2;
                ctx.fillStyle = dv >= 0 ? COLORS.deltaBuy : COLORS.deltaSell;
                ctx.fillRect(xMid - bwv, dTop, bwv * 2, dH2);
                // Texto no centro da barra
                if (barW >= 26 && dH2 >= 12) {
                    const dt = Math.abs(dv) >= 1000
                        ? (dv >= 0 ? '+' : '-') + (Math.abs(dv) / 1000).toFixed(1) + 'K'
                        : (dv >= 0 ? '+' : '') + String(dv);
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 9px Consolas, monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    ctx.fillText(dt, xMid, (dTop + deltaBot) / 2);
                }

                // VOLUME bars: ASK azul (esquerda), BID rosa (direita), coladas em xMid
                const halfW = bwv * 0.96;
                const askRatio = Math.min(1.0, ask / maxVol);
                const bidRatio = Math.min(1.0, bid / maxVol);
                const askH = Math.max(3, volH * askRatio);
                const bidH = Math.max(3, volH * bidRatio);
                ctx.fillStyle = COLORS.volAsk;
                ctx.fillRect(xMid - halfW, volBot - askH, halfW, askH);
                ctx.fillStyle = COLORS.volBid;
                ctx.fillRect(xMid, volBot - bidH, halfW, bidH);
                // Numero do VOLUME TOTAL (ASK + BID), igual ao Oraculo
                const sideVol = ask + bid;
                const vt = sideVol >= 1000
                    ? (sideVol / 1000).toFixed(1) + 'K'
                    : String(sideVol);
                if (barW >= 22) {
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 9px Consolas, monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'bottom';
                    ctx.fillText(vt, xMid, volBot - 1);
                }

                // DAY ID (cluster index no dia)
                const did = dayIds[i];
                if (did != null && barW >= 18) {
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 9px Consolas, monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    ctx.fillText(String(did), xMid, (dayIdTop + dayIdBot) / 2);
                }
            });

            // TIME BAR branca com HH:MM + DD/MM/YYYY
            const tbY = this.layout.timeBarTop;
            ctx.fillStyle = COLORS.timeBarBg;
            ctx.fillRect(0, tbY, w, timeBarH);
            ctx.strokeStyle = COLORS.timeBarBorder;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(0, tbY);
            ctx.lineTo(w, tbY);
            ctx.stroke();

            const labelStep = Math.max(1, Math.ceil(70 / Math.max(barW, 1)));
            ctx.fillStyle = COLORS.timeBarText;
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            visible.forEach((cl, i) => {
                if (i % labelStep !== 0) return;
                if (!cl || !cl.t) return;
                const x = leftPad + i * barW + barW / 2;
                const timePart = cl.t.slice(11, 16);
                const dateRaw = cl.t.slice(0, 10);
                const datePart = dateRaw.length === 10
                    ? `${dateRaw.slice(8, 10)}/${dateRaw.slice(5, 7)}/${dateRaw.slice(0, 4)}`
                    : '';
                ctx.font = 'bold 11px Consolas, monospace';
                ctx.fillText(timePart, x, tbY + 12);
                ctx.font = '9px Consolas, monospace';
                ctx.fillText(datePart, x, tbY + 28);
            });

            // Grids separando as secoes
            ctx.strokeStyle = COLORS.grid;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(0, deltaTop);
            ctx.lineTo(w, deltaTop);
            ctx.moveTo(0, deltaBot);
            ctx.lineTo(w, deltaBot);
            ctx.moveTo(0, volBot);
            ctx.lineTo(w, volBot);
            ctx.stroke();
        },

        _highlightSelected(visible, leftPad, barW, priceToY) {
            const i = visible.findIndex(c => c.idx === this.selectedIdx);
            if (i < 0) return;
            const cl = visible[i];
            const x = leftPad + i * barW;
            const yH = priceToY(cl.high);
            const yL = priceToY(cl.low);
            this.ctx.strokeStyle = '#ffcc00';
            this.ctx.lineWidth = 2;
            this.ctx.setLineDash([4, 2]);
            this.ctx.strokeRect(x, yH - 4, barW, yL - yH + 8);
            this.ctx.setLineDash([]);
        },
    };

    // Expoe COLORS pra theme.js poder aplicar personalizacoes
    window.__VIEWER_COLORS = COLORS;
    window.Viewer = Viewer;

    // Conecta Theme.onChange -> redraw do grafico (se Theme ja carregou)
    function hookTheme() {
        if (!window.Theme) return;
        window.Theme.init();
        window.Theme.onChange(() => {
            if (Viewer.canvas) Viewer.draw();
        });
    }
    if (document.readyState === 'complete'
        || document.readyState === 'interactive') {
        hookTheme();
    } else {
        document.addEventListener('DOMContentLoaded', hookTheme);
    }
})();
