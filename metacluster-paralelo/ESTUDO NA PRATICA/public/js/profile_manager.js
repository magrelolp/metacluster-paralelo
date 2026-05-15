/*
 * ProfileManager: salva/carrega PERFIS COMPLETOS de configuracao do
 * grafico (cores + zoom vertical + zoom horizontal + panY + ancoras H/V).
 *
 * Diferente do Theme (que so gerencia cores), o Profile inclui TODO o
 * estado visual/de viewport. Pode ser marcado como "auto-aplicar" pra
 * carregar automaticamente em todo quiz/exercicio.
 *
 * Storage keys:
 *   fac_trader_profiles_v1: { [name]: profile }
 *   fac_trader_profile_autoload_v1: profile name ou null
 */
(function() {
    'use strict';

    const STORAGE_KEY = 'fac_trader_profiles_v1';
    const AUTOLOAD_KEY = 'fac_trader_profile_autoload_v1';

    function _load() {
        try {
            const raw = localStorage.getItem(STORAGE_KEY) || '{}';
            return JSON.parse(raw);
        } catch { return {}; }
    }
    function _save(all) {
        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(all)); }
        catch {}
    }
    function _esc(s) {
        const d = document.createElement('div');
        d.textContent = s == null ? '' : String(s);
        return d.innerHTML;
    }

    function captureCurrent() {
        const V = window.Viewer || {};
        const T = window.Theme || null;
        return {
            savedAt: new Date().toISOString(),
            zoomY: V.zoomY,
            zoomX: V.zoomX,
            viewCount: V.viewCount,
            panY: V.panY,
            anchorH: V.anchorH,
            anchorV: V.anchorV,
            // Cores: pega o override ativo do Theme (so as diferencas)
            colors: T ? Object.assign({}, T._active || {}) : {},
        };
    }

    function applyProfile(p) {
        if (!p) return;
        const V = window.Viewer || {};
        if (p.zoomY != null) V.zoomY = p.zoomY;
        if (p.zoomX != null) V.zoomX = p.zoomX;
        if (p.viewCount != null) V.viewCount = p.viewCount;
        if (p.panY != null) V.panY = p.panY;
        if (typeof p.anchorH === 'boolean' && V.toggleAnchorH) {
            V.toggleAnchorH(p.anchorH);
        }
        if (typeof p.anchorV === 'boolean' && V.toggleAnchorV) {
            V.toggleAnchorV(p.anchorV);
        }
        if (p.colors && window.Theme) {
            window.Theme._active = Object.assign({}, p.colors);
            window.Theme._saveActive();
            window.Theme._applyToGlobal();
            window.Theme._emit();
        }
        if (V.draw) V.draw();
    }

    const ProfileManager = {
        list() {
            const all = _load();
            return Object.keys(all).sort().map(k => ({
                name: k, ...all[k]
            }));
        },

        saveAs(name) {
            if (!name) throw new Error('Nome do perfil vazio');
            const all = _load();
            all[name] = captureCurrent();
            _save(all);
        },

        load(name) {
            const all = _load();
            const p = all[name];
            if (!p) throw new Error('Perfil nao encontrado: ' + name);
            applyProfile(p);
        },

        delete(name) {
            const all = _load();
            delete all[name];
            _save(all);
            // Se esse era o autoload, limpa
            if (this.getAutoload() === name) this.setAutoload(null);
        },

        getAutoload() {
            try { return localStorage.getItem(AUTOLOAD_KEY) || null; }
            catch { return null; }
        },

        setAutoload(name) {
            try {
                if (name) localStorage.setItem(AUTOLOAD_KEY, name);
                else localStorage.removeItem(AUTOLOAD_KEY);
            } catch {}
        },

        // Carrega o perfil autoload (se houver). Chamado pelos entry
        // points do quiz/exercicio.
        applyAutoload() {
            const name = this.getAutoload();
            if (!name) return false;
            const all = _load();
            const p = all[name];
            if (!p) return false;
            applyProfile(p);
            return true;
        },

        // Abre o modal de gerenciamento de perfis
        openManager() {
            const profiles = this.list();
            const autoload = this.getAutoload();
            const rows = profiles.length > 0 ? profiles.map(p => `
                <div class="pm-row ${autoload === p.name ? 'pm-auto' : ''}">
                    <div class="pm-info">
                        <div class="pm-name">${_esc(p.name)}</div>
                        <div class="pm-meta">
                            ZoomV: ${(p.zoomY||1).toFixed(1)}x |
                            AncoraH: ${p.anchorH ? 'on' : 'off'} |
                            AncoraV: ${p.anchorV ? 'on' : 'off'} |
                            Cores: ${Object.keys(p.colors || {}).length} custom
                        </div>
                    </div>
                    <div class="pm-actions">
                        <button class="pm-btn" data-act="load"
                            data-name="${_esc(p.name)}">Carregar</button>
                        <button class="pm-btn ${autoload === p.name ? 'pm-btn-on' : ''}"
                            data-act="auto" data-name="${_esc(p.name)}">
                            ${autoload === p.name ? '✓ Auto' : 'Auto'}
                        </button>
                        <button class="pm-btn" data-act="share"
                            data-name="${_esc(p.name)}">Compartilhar</button>
                        <button class="pm-btn pm-btn-danger" data-act="del"
                            data-name="${_esc(p.name)}">&#x2715;</button>
                    </div>
                </div>
            `).join('') : '<div class="pm-empty">Nenhum perfil salvo ainda.</div>';
            const bodyHTML = `
                <div class="pm-save-row">
                    <input type="text" id="pm-new-name"
                        placeholder="Nome do novo perfil (ex: Minha config)"
                        class="pm-input">
                    <button class="pm-btn pm-btn-primary" id="pm-save">
                        Salvar Atual
                    </button>
                </div>
                <div class="pm-hint">
                    Salva cores + zoom vertical/horizontal + posicao + ancoras.
                    Marcar "Auto" aplica automaticamente ao abrir
                    qualquer quiz/exercicio.
                </div>
                <div class="pm-list">${rows}</div>
            `;
            window.FancyPopup.show({
                kind: 'info',
                placement: 'center',
                title: '⚙️ Perfis de Configuracao',
                bodyHTML: bodyHTML,
                closable: true,
                okText: 'Fechar',
                onOk: () => window.FancyPopup.hide(),
            });
            setTimeout(() => this._bindManagerActions(), 0);
        },

        _bindManagerActions() {
            const saveBtn = document.getElementById('pm-save');
            const input = document.getElementById('pm-new-name');
            if (saveBtn && input) {
                saveBtn.addEventListener('click', () => {
                    const name = (input.value || '').trim();
                    if (!name) { alert('Digite um nome.'); return; }
                    try {
                        this.saveAs(name);
                        window.FancyPopup.hide();
                        setTimeout(() => this.openManager(), 150);
                    } catch (e) { alert('Erro: ' + e.message); }
                });
            }
            document.querySelectorAll('.pm-btn[data-act]').forEach(btn => {
                btn.addEventListener('click', () => {
                    const act = btn.dataset.act;
                    const name = btn.dataset.name;
                    if (act === 'load') {
                        this.load(name);
                        // Feedback rapido
                        btn.textContent = '✓ Carregado';
                        setTimeout(() => {
                            window.FancyPopup.hide();
                        }, 700);
                    } else if (act === 'auto') {
                        const cur = this.getAutoload();
                        this.setAutoload(cur === name ? null : name);
                        window.FancyPopup.hide();
                        setTimeout(() => this.openManager(), 120);
                    } else if (act === 'del') {
                        if (!confirm(`Excluir perfil "${name}"?`)) return;
                        this.delete(name);
                        window.FancyPopup.hide();
                        setTimeout(() => this.openManager(), 120);
                    } else if (act === 'share') {
                        if (window.Social) {
                            window.FancyPopup.hide();
                            setTimeout(() => {
                                window.Social.showShareDialog({
                                    title: `Compartilhar perfil "${name}"`,
                                    preview: `Configurei meu grafico como "${name}" e ficou muito bom. Experimenta!`,
                                });
                            }, 150);
                        }
                    }
                });
            });
        },
    };

    window.ProfileManager = ProfileManager;

    // Auto-apply no load de qualquer pagina de quiz/exercicio
    document.addEventListener('DOMContentLoaded', () => {
        // Espera Viewer inicializar
        setTimeout(() => {
            try { ProfileManager.applyAutoload(); } catch {}
        }, 500);
    });
})();
