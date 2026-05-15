/*
 * Theme.js - personalizacao de cores do grafico.
 *
 * Objetivo: cada aluno poder ajustar as cores do grafico (fundo, clusters,
 * barras, textos, marcadores) e salvar/compartilhar perfis nomeados.
 *
 * Arquitetura: Theme.storage abstrai a camada de persistencia. Hoje usa
 * localStorage; futuramente sera substituido por chamadas HTTP ao backend
 * do site principal onde cada aluno tem seu login. A estrutura dos perfis
 * ja esta no formato portavel { name, colors, updatedAt }.
 */
(function() {
    'use strict';

    // ---------- Defaults ----------
    // IMPORTANTE: precisa bater com COLORS em viewer.js. Mantemos copia aqui
    // pra Theme ter autonomia. Se mudar defaults, atualizar nos dois lugares.
    const DEFAULTS = {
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

    // Grupos organizados pra UI do editor. Label em portugues + sigla.
    const GROUPS = [
        {
            title: 'Fundo do Grafico e Grade',
            items: [
                ['bg', 'Fundo do grafico'],
                ['grid', 'Cor da grade'],
                ['gridText', 'Texto da grade (precos)'],
            ],
        },
        {
            title: 'Clusters - Bordas e Preenchimento',
            items: [
                ['borderBuy', 'Borda do cluster de COMPRA'],
                ['borderSell', 'Borda do cluster de VENDA'],
                ['bgBuy', 'Fundo do cluster de COMPRA (com transparencia)', 'rgba'],
                ['bgSell', 'Fundo do cluster de VENDA (com transparencia)', 'rgba'],
                ['wickBuy', 'Pavio do cluster de COMPRA'],
                ['wickSell', 'Pavio do cluster de VENDA'],
            ],
        },
        {
            title: 'Clusters - Niveis e POC',
            items: [
                ['levelBuy', 'Nivel de COMPRA (ASK > BID)'],
                ['levelSell', 'Nivel de VENDA (BID > ASK)'],
                ['pocBuy', 'POC (Point of Control) de COMPRA'],
                ['pocSell', 'POC (Point of Control) de VENDA'],
                ['poc', 'Linha amarela POC (destaque)'],
            ],
        },
        {
            title: 'Textos dos Niveis dos Clusters',
            items: [
                ['textAsk', 'Texto ASK (compra agressiva)'],
                ['textBid', 'Texto BID (venda agressiva)'],
                ['textCenter', 'Texto centralizado (ASK+BID)'],
            ],
        },
        {
            title: 'Marcadores de Analise (nao aparecem em exercicio)',
            items: [
                ['markerEc', 'EC (Excesso de Compra)'],
                ['markerAc', 'AC (Ausencia de Compra)'],
                ['markerEv', 'EV (Excesso de Venda)'],
                ['markerAv', 'AV (Ausencia de Venda)'],
                ['markerPc', 'PC (Progressao de Compra)'],
                ['markerRc', 'RC (Regressao de Compra)'],
                ['markerPv', 'PV (Progressao de Venda)'],
                ['markerRv', 'RV (Regressao de Venda)'],
                ['markerExTopo', 'EX.TOPO (Excesso que Sai no Topo)'],
                ['markerExFundo', 'EX.FUNDO (Excesso que Sai no Fundo)'],
            ],
        },
        {
            title: 'Barra de Delta',
            items: [
                ['deltaBuy', 'Barra de Delta POSITIVO (compra)'],
                ['deltaSell', 'Barra de Delta NEGATIVO (venda)'],
                ['barBg', 'Fundo das barras (Delta e Volume)'],
            ],
        },
        {
            title: 'Barras de Volume',
            items: [
                ['volAsk', 'Volume ASK (azul)'],
                ['volBid', 'Volume BID (rosa)'],
            ],
        },
        {
            title: 'Barra de Tempo (data/hora na base)',
            items: [
                ['timeBarBg', 'Fundo da barra de tempo'],
                ['timeBarText', 'Texto (data e hora) da barra de tempo'],
                ['timeBarBorder', 'Borda da barra de tempo'],
            ],
        },
        {
            title: 'Ordens (simulador)',
            items: [
                ['entryBuy', 'Linha de entrada COMPRA'],
                ['entrySell', 'Linha de entrada VENDA'],
                ['tpLine', 'Linha de Take Profit (TP)'],
                ['slLine', 'Linha de Stop Loss (SL)'],
                ['entryText', 'Texto das ordens'],
                ['win', 'WIN (ordem ganha)'],
                ['loss', 'LOSS (ordem perdida)'],
            ],
        },
    ];

    // Keys de storage. Agrupadas em um objeto pra facilitar migrar pro backend.
    const KEYS = {
        active: 'fac_trader_theme_active_v1',
        profiles: 'fac_trader_theme_profiles_v1',
    };

    // ---------- Storage abstraction ----------
    // Substituir por API HTTP quando integrar ao site principal.
    // Interface: get(key) -> string|null; set(key, value); del(key)
    const storage = {
        get(key) {
            try { return localStorage.getItem(key); } catch { return null; }
        },
        set(key, value) {
            try { localStorage.setItem(key, value); } catch {}
        },
        del(key) {
            try { localStorage.removeItem(key); } catch {}
        },
    };

    // ---------- Helpers rgba / hex ----------
    function rgbaToHex(rgba) {
        const m = /rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i.exec(rgba);
        if (!m) return '#000000';
        const r = parseInt(m[1], 10), g = parseInt(m[2], 10), b = parseInt(m[3], 10);
        return '#' + [r, g, b].map(v =>
            v.toString(16).padStart(2, '0')).join('');
    }
    function rgbaAlpha(rgba) {
        const m = /rgba\([^)]*,\s*([\d.]+)\s*\)/i.exec(rgba);
        return m ? parseFloat(m[1]) : 1.0;
    }
    function hexToRgbTuple(hex) {
        const h = hex.replace('#', '');
        const full = h.length === 3
            ? h.split('').map(c => c + c).join('')
            : h.padEnd(6, '0');
        return [
            parseInt(full.substr(0, 2), 16),
            parseInt(full.substr(2, 2), 16),
            parseInt(full.substr(4, 2), 16),
        ];
    }
    function buildRgba(hex, alpha) {
        const [r, g, b] = hexToRgbTuple(hex);
        return `rgba(${r}, ${g}, ${b}, ${alpha})`;
    }

    // ---------- Theme module ----------
    const Theme = {
        DEFAULTS: DEFAULTS,
        GROUPS: GROUPS,
        storage: storage,
        _active: {},          // overrides em memoria (apenas as cores alteradas)
        _listeners: [],       // callbacks chamados quando cor muda
        _editorBuilt: false,

        init() {
            // Carrega overrides salvos e aplica ao COLORS global
            this._active = this._loadActive();
            this._applyToGlobal();
            // Emite evento inicial pra redraw caso Viewer ja tenha inicializado
            this._emit();
        },

        onChange(cb) {
            if (typeof cb === 'function') this._listeners.push(cb);
        },

        _emit() {
            for (const cb of this._listeners) {
                try { cb(); } catch (_e) {}
            }
        },

        // Coleta cor final (default + override) em formato direto usavel no canvas
        get(key) {
            if (key in this._active) return this._active[key];
            return DEFAULTS[key];
        },

        // Colors = { key: value } mescla defaults + active
        getAll() {
            return Object.assign({}, DEFAULTS, this._active);
        },

        set(key, value) {
            if (value === DEFAULTS[key]) {
                delete this._active[key];
            } else {
                this._active[key] = value;
            }
            this._saveActive();
            this._applyToGlobal();
            this._emit();
        },

        reset() {
            this._active = {};
            this._saveActive();
            this._applyToGlobal();
            this._emit();
        },

        _applyToGlobal() {
            // viewer.js expoe window.__VIEWER_COLORS
            const target = window.__VIEWER_COLORS;
            if (!target) return;
            const merged = this.getAll();
            for (const k of Object.keys(DEFAULTS)) {
                target[k] = merged[k];
            }
        },

        _loadActive() {
            const raw = storage.get(KEYS.active);
            if (!raw) return {};
            try { return JSON.parse(raw) || {}; } catch { return {}; }
        },

        _saveActive() {
            storage.set(KEYS.active, JSON.stringify(this._active));
        },

        // ---------- Perfis ----------
        listProfiles() {
            const raw = storage.get(KEYS.profiles);
            if (!raw) return [];
            try {
                const arr = JSON.parse(raw);
                return Array.isArray(arr) ? arr : [];
            } catch { return []; }
        },

        saveProfile(name) {
            const cleanName = String(name || '').trim();
            if (!cleanName) throw new Error('Nome do perfil vazio');
            const profiles = this.listProfiles();
            const colors = this.getAll();
            const now = new Date().toISOString();
            const idx = profiles.findIndex(p => p.name === cleanName);
            const entry = { name: cleanName, colors, updatedAt: now };
            if (idx >= 0) {
                entry.createdAt = profiles[idx].createdAt || now;
                profiles[idx] = entry;
            } else {
                entry.createdAt = now;
                profiles.push(entry);
            }
            storage.set(KEYS.profiles, JSON.stringify(profiles));
        },

        loadProfile(name) {
            const profiles = this.listProfiles();
            const p = profiles.find(x => x.name === name);
            if (!p) throw new Error('Perfil nao encontrado: ' + name);
            // Aplica so as chaves validas, pra evitar lixo
            const next = {};
            for (const k of Object.keys(DEFAULTS)) {
                if (k in p.colors) next[k] = p.colors[k];
            }
            this._active = {};
            for (const k of Object.keys(next)) {
                if (next[k] !== DEFAULTS[k]) this._active[k] = next[k];
            }
            this._saveActive();
            this._applyToGlobal();
            this._emit();
        },

        deleteProfile(name) {
            const profiles = this.listProfiles().filter(p => p.name !== name);
            storage.set(KEYS.profiles, JSON.stringify(profiles));
        },

        exportJson() {
            // Exporta tanto o ativo quanto os perfis (pra backup completo)
            return JSON.stringify({
                version: 1,
                active: this.getAll(),
                profiles: this.listProfiles(),
                exportedAt: new Date().toISOString(),
            }, null, 2);
        },

        importJson(str) {
            const data = JSON.parse(str);
            if (!data || typeof data !== 'object') {
                throw new Error('JSON invalido');
            }
            if (data.active && typeof data.active === 'object') {
                this._active = {};
                for (const k of Object.keys(DEFAULTS)) {
                    if (k in data.active && data.active[k] !== DEFAULTS[k]) {
                        this._active[k] = data.active[k];
                    }
                }
                this._saveActive();
            }
            if (Array.isArray(data.profiles)) {
                storage.set(KEYS.profiles, JSON.stringify(data.profiles));
            }
            this._applyToGlobal();
            this._emit();
        },

        // ---------- UI ----------
        openEditor() {
            this._buildEditor();
            const bd = document.getElementById('theme-editor');
            if (bd) {
                bd.classList.add('show');
                this._refreshEditor();
            }
        },

        closeEditor() {
            const bd = document.getElementById('theme-editor');
            if (bd) bd.classList.remove('show');
        },

        _buildEditor() {
            if (this._editorBuilt) return;
            this._editorBuilt = true;

            const bd = document.createElement('div');
            bd.id = 'theme-editor';
            bd.className = 'theme-editor-backdrop';
            bd.innerHTML = `
                <div class="theme-editor">
                    <div class="theme-editor-head">
                        <h3>Personalizar Cores do Grafico</h3>
                        <button class="theme-close"
                                title="Fechar">&#x2715;</button>
                    </div>
                    <div class="theme-editor-profiles">
                        <label>Perfil atual:</label>
                        <select id="theme-profile-select">
                            <option value="">(nenhum)</option>
                        </select>
                        <button class="theme-btn" id="theme-load">Carregar</button>
                        <button class="theme-btn theme-btn-danger"
                                id="theme-delete">Excluir</button>
                        <input type="text" id="theme-profile-name"
                               placeholder="Nome do novo perfil"
                               class="theme-input">
                        <button class="theme-btn theme-btn-primary"
                                id="theme-save">Salvar Perfil</button>
                    </div>
                    <div class="theme-editor-actions">
                        <button class="theme-btn" id="theme-reset">
                            Restaurar Cores Padrao
                        </button>
                        <button class="theme-btn" id="theme-export">
                            Exportar (JSON)
                        </button>
                        <button class="theme-btn" id="theme-import">
                            Importar (JSON)
                        </button>
                    </div>
                    <div class="theme-editor-groups" id="theme-groups"></div>
                </div>
            `;
            document.body.appendChild(bd);

            // Monta os grupos de cores
            const groupsEl = bd.querySelector('#theme-groups');
            for (const group of GROUPS) {
                const gEl = document.createElement('div');
                gEl.className = 'theme-group';
                gEl.innerHTML = `<h4>${group.title}</h4>`;
                const list = document.createElement('div');
                list.className = 'theme-group-list';
                for (const [key, label, kind] of group.items) {
                    list.appendChild(this._buildRow(key, label, kind || 'hex'));
                }
                gEl.appendChild(list);
                groupsEl.appendChild(gEl);
            }

            // Binds
            bd.querySelector('.theme-close').addEventListener('click',
                () => this.closeEditor());
            bd.addEventListener('click', (e) => {
                if (e.target === bd) this.closeEditor();
            });
            bd.querySelector('#theme-reset').addEventListener('click', () => {
                if (confirm('Restaurar todas as cores para o padrao?')) {
                    this.reset();
                    this._refreshEditor();
                }
            });
            bd.querySelector('#theme-save').addEventListener('click',
                () => this._onSaveProfile());
            bd.querySelector('#theme-load').addEventListener('click',
                () => this._onLoadProfile());
            bd.querySelector('#theme-delete').addEventListener('click',
                () => this._onDeleteProfile());
            bd.querySelector('#theme-export').addEventListener('click',
                () => this._onExport());
            bd.querySelector('#theme-import').addEventListener('click',
                () => this._onImport());
        },

        _buildRow(key, label, kind) {
            const row = document.createElement('div');
            row.className = 'theme-row';
            row.dataset.key = key;
            row.dataset.kind = kind;
            if (kind === 'rgba') {
                row.innerHTML = `
                    <span class="theme-label">${label}</span>
                    <input type="color" class="theme-color"
                           data-role="color">
                    <input type="text" class="theme-hex"
                           data-role="hex" maxlength="7">
                    <label class="theme-alpha-label">
                        Alpha
                        <input type="range" min="0" max="100" step="1"
                               class="theme-alpha" data-role="alpha">
                        <span class="theme-alpha-val" data-role="alpha-val"></span>
                    </label>
                    <button class="theme-btn-reset"
                            data-role="reset-one"
                            title="Restaurar padrao">&#x21BA;</button>
                `;
            } else {
                row.innerHTML = `
                    <span class="theme-label">${label}</span>
                    <input type="color" class="theme-color"
                           data-role="color">
                    <input type="text" class="theme-hex"
                           data-role="hex" maxlength="7">
                    <button class="theme-btn-reset"
                            data-role="reset-one"
                            title="Restaurar padrao">&#x21BA;</button>
                `;
            }
            // Binds de eventos
            const colorEl = row.querySelector('[data-role="color"]');
            const hexEl = row.querySelector('[data-role="hex"]');
            const alphaEl = row.querySelector('[data-role="alpha"]');
            const alphaValEl = row.querySelector('[data-role="alpha-val"]');
            const resetEl = row.querySelector('[data-role="reset-one"]');

            const commit = () => {
                const hex = hexEl.value.trim();
                if (!/^#[0-9a-fA-F]{6}$/.test(hex)) return;
                if (kind === 'rgba') {
                    const a = (parseInt(alphaEl.value, 10) || 0) / 100;
                    this.set(key, buildRgba(hex, a));
                } else {
                    this.set(key, hex);
                }
            };
            colorEl.addEventListener('input', () => {
                hexEl.value = colorEl.value;
                commit();
            });
            hexEl.addEventListener('change', () => {
                if (!/^#[0-9a-fA-F]{6}$/.test(hexEl.value)) {
                    hexEl.value = colorEl.value;
                    return;
                }
                colorEl.value = hexEl.value;
                commit();
            });
            if (alphaEl) {
                alphaEl.addEventListener('input', () => {
                    alphaValEl.textContent = alphaEl.value + '%';
                    commit();
                });
            }
            resetEl.addEventListener('click', () => {
                this.set(key, DEFAULTS[key]);
                this._refreshRow(row);
            });
            return row;
        },

        _refreshEditor() {
            const bd = document.getElementById('theme-editor');
            if (!bd) return;
            bd.querySelectorAll('.theme-row').forEach(row => {
                this._refreshRow(row);
            });
            this._refreshProfileSelect();
        },

        _refreshRow(row) {
            const key = row.dataset.key;
            const kind = row.dataset.kind;
            const val = this.get(key);
            const colorEl = row.querySelector('[data-role="color"]');
            const hexEl = row.querySelector('[data-role="hex"]');
            const alphaEl = row.querySelector('[data-role="alpha"]');
            const alphaValEl = row.querySelector('[data-role="alpha-val"]');
            let hex;
            let alpha;
            if (kind === 'rgba') {
                hex = rgbaToHex(val);
                alpha = Math.round(rgbaAlpha(val) * 100);
            } else {
                hex = val;
            }
            colorEl.value = hex;
            hexEl.value = hex;
            if (alphaEl) {
                alphaEl.value = String(alpha);
                alphaValEl.textContent = alpha + '%';
            }
        },

        _refreshProfileSelect() {
            const sel = document.getElementById('theme-profile-select');
            if (!sel) return;
            const profiles = this.listProfiles();
            sel.innerHTML = '<option value="">(nenhum)</option>'
                + profiles.map(p => `<option value="${this._escape(p.name)}">`
                    + this._escape(p.name) + '</option>').join('');
        },

        _escape(s) {
            return String(s).replace(/[&<>"']/g, c => ({
                '&': '&amp;', '<': '&lt;', '>': '&gt;',
                '"': '&quot;', "'": '&#39;',
            }[c]));
        },

        _onSaveProfile() {
            const input = document.getElementById('theme-profile-name');
            const name = (input.value || '').trim();
            if (!name) {
                alert('Digite um nome para o perfil.');
                return;
            }
            try {
                this.saveProfile(name);
                input.value = '';
                this._refreshProfileSelect();
                alert('Perfil "' + name + '" salvo.');
            } catch (e) {
                alert('Erro ao salvar: ' + e.message);
            }
        },

        _onLoadProfile() {
            const sel = document.getElementById('theme-profile-select');
            const name = sel.value;
            if (!name) {
                alert('Escolha um perfil na lista.');
                return;
            }
            try {
                this.loadProfile(name);
                this._refreshEditor();
            } catch (e) {
                alert('Erro ao carregar: ' + e.message);
            }
        },

        _onDeleteProfile() {
            const sel = document.getElementById('theme-profile-select');
            const name = sel.value;
            if (!name) return;
            if (!confirm('Excluir perfil "' + name + '"?')) return;
            this.deleteProfile(name);
            this._refreshProfileSelect();
        },

        _onExport() {
            const json = this.exportJson();
            const w = window.open('', '_blank');
            if (!w) {
                // Fallback: copia pro clipboard
                navigator.clipboard.writeText(json).then(
                    () => alert('JSON copiado para a area de transferencia.'),
                    () => alert(json));
                return;
            }
            w.document.write(
                '<html><head><title>Tema exportado</title></head>'
                + '<body><h3>Copie e cole para compartilhar:</h3>'
                + '<textarea style="width:98%;height:80vh;">'
                + this._escape(json)
                + '</textarea></body></html>');
        },

        _onImport() {
            const str = prompt('Cole o JSON do tema (ou do backup):');
            if (!str) return;
            try {
                this.importJson(str);
                this._refreshEditor();
                alert('Tema importado com sucesso.');
            } catch (e) {
                alert('Erro ao importar: ' + e.message);
            }
        },
    };

    window.Theme = Theme;
})();
