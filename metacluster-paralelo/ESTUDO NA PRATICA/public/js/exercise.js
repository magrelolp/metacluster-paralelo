/*
 * Exercise mode: aluno identifica padroes clicando em clusters.
 * Carrega um "dia" aleatorio de cada vez. Ao acertar, carrega outro.
 *
 * Arquitetura: EXERCISE_TYPES e um dict de validadores pluggaveis.
 * Cada tipo define:
 *   selections: quantos cliques (1 ou 4)
 *   patternKey: chave em variant.patterns[] (pra contar quantos existem)
 *   shortLabel, fullLabel: texto na UI e feedback
 *   findAll(clusters): indices ou pares onde o padrao ocorre (fallback se
 *     variant.patterns[key] nao existir)
 *   validate(sel, clusters): null se acerto, array de mensagens se erro
 *   successMsg(): mensagem de parabens pedagogica
 *   isUsed(pattern, used): helper pra contar quantos ainda nao foram achados
 */
(function() {
    'use strict';

    // ---------- Helpers ----------
    function vol(cl) {
        return (cl.ask || 0) + (cl.bid || 0);
    }
    function sign(n) {
        return n >= 0 ? '+' : '';
    }

    // Validadores de direcao com mensagens pedagogicas. dirWanted = 1 (buy),
    // -1 (sell). idx e o indice exibido ao aluno, label e o texto do papel
    // no padrao (ex: "1o, base do padrao").
    function checkDir(cl, dirWanted, idx, label) {
        const d = cl.delta || 0;
        if (dirWanted === 1 && d <= 0) {
            return `Cluster <b>#${idx}</b> (${label}): tem que ser de `
                + `<b>Compra</b> (Delta maior que zero), mas e de <b>Venda</b> `
                + `(Delta = ${d}).`;
        }
        if (dirWanted === -1 && d >= 0) {
            return `Cluster <b>#${idx}</b> (${label}): tem que ser de `
                + `<b>Venda</b> (Delta menor que zero), mas e de <b>Compra</b> `
                + `(Delta = ${sign(d)}${d}).`;
        }
        return null;
    }

    function checkVolGreater(cur, prev, curIdx, prevIdx, ctx) {
        const vc = vol(cur);
        const vp = vol(prev);
        if (vc <= vp) {
            return `Volume do Cluster <b>#${curIdx}</b> (<b>${vc}</b>) precisa `
                + `ser <b>MAIOR</b> que o Volume do Cluster #${prevIdx} `
                + `(${vp})${ctx ? '. ' + ctx : '.'}`;
        }
        return null;
    }

    function checkVolLess(cur, prev, curIdx, prevIdx, ctx) {
        const vc = vol(cur);
        const vp = vol(prev);
        if (vc >= vp) {
            return `Volume do Cluster <b>#${curIdx}</b> (<b>${vc}</b>) precisa `
                + `ser <b>MENOR</b> que o Volume do Cluster #${prevIdx} `
                + `(${vp})${ctx ? '. ' + ctx : '.'}`;
        }
        return null;
    }

    // ---------- Single-cluster validators ----------
    function makeDoubleValidator(
        { dir, volRel, name, patternKey, dirLabel }
    ) {
        // dir: 1 (buy) ou -1 (sell)
        // volRel: 'gt' (excesso, vol aumentou) ou 'lt' (ausencia, vol caiu)
        // name: nome curto pra mensagem (ex: "Excesso de Compra (EC)")
        // dirLabel: "Compra" ou "Venda"
        return {
            selections: 1,
            patternKey: patternKey,
            shortLabel: name,
            findAll(clusters) {
                const out = [];
                for (let i = 1; i < clusters.length; i++) {
                    const cur = clusters[i], prev = clusters[i - 1];
                    if ((cur.delta || 0) * dir <= 0) continue;
                    if ((prev.delta || 0) * dir <= 0) continue;
                    const vc = vol(cur), vp = vol(prev);
                    if (volRel === 'gt' && vc > vp) out.push(i);
                    else if (volRel === 'lt' && vc < vp) out.push(i);
                }
                return out;
            },
            validate(sel, clusters) {
                const i = sel[0];
                if (i <= 0) {
                    return [`Nao existe cluster anterior ao Cluster #${i} `
                        + `para comparar. Escolha outro cluster.`];
                }
                const cur = clusters[i];
                const prev = clusters[i - 1];
                const errs = [];
                const e1 = checkDir(cur, dir, i, 'o cluster clicado');
                if (e1) errs.push(e1);
                const e2 = checkDir(prev, dir, i - 1, 'o cluster anterior');
                if (e2) errs.push(e2);
                if (errs.length === 0) {
                    const volCheck = volRel === 'gt'
                        ? checkVolGreater(cur, prev, i, i - 1,
                            `Sem o <b>aumento</b> de volume nao e ${name}.`)
                        : checkVolLess(cur, prev, i, i - 1,
                            `Sem a <b>queda</b> de volume nao e ${name}.`);
                    if (volCheck) errs.push(volCheck);
                }
                return errs.length === 0 ? null : errs;
            },
            successMsg(i) {
                const rel = volRel === 'gt' ? 'MAIOR' : 'MENOR';
                const why = volRel === 'gt'
                    ? `Indica ${dirLabel.toLowerCase()}dores agressivos `
                      + `entrando com mais forca.`
                    : `Indica ${dirLabel.toLowerCase()}dores perdendo forca `
                      + `em relacao ao cluster anterior.`;
                return `Cluster <b>#${i}</b> e um <b>${name}</b>: tem Delta `
                    + `de <b>${dirLabel}</b>, o cluster anterior tambem e de `
                    + `${dirLabel}, e o Volume Total e <b>${rel}</b> que o do `
                    + `anterior. ${why}`;
            },
        };
    }

    function makeTripleValidator(
        { dir, peak, name, patternKey, dirLabel }
    ) {
        // dir: 1 (buy) ou -1 (sell)
        // peak: true = volume meio > vizinhos (progressao), false = menor (regressao)
        return {
            selections: 1,
            patternKey: patternKey,
            shortLabel: name,
            findAll(clusters) {
                const out = [];
                for (let i = 1; i < clusters.length - 1; i++) {
                    const a = clusters[i - 1];
                    const b = clusters[i];
                    const c = clusters[i + 1];
                    if ((a.delta || 0) * dir <= 0) continue;
                    if ((b.delta || 0) * dir <= 0) continue;
                    if ((c.delta || 0) * dir <= 0) continue;
                    const va = vol(a), vb = vol(b), vc = vol(c);
                    if (peak && vb > va && vb > vc) out.push(i);
                    else if (!peak && vb < va && vb < vc) out.push(i);
                }
                return out;
            },
            validate(sel, clusters) {
                const i = sel[0];
                if (i <= 0 || i >= clusters.length - 1) {
                    return [`Cluster #${i}: precisa ter UM cluster antes E UM `
                        + `depois para comparar. Esse esta na ponta.`];
                }
                const a = clusters[i - 1];
                const b = clusters[i];
                const c = clusters[i + 1];
                const errs = [];
                const e1 = checkDir(b, dir, i, 'cluster clicado, do meio');
                if (e1) errs.push(e1);
                const e2 = checkDir(a, dir, i - 1, 'cluster anterior');
                if (e2) errs.push(e2);
                const e3 = checkDir(c, dir, i + 1, 'cluster posterior');
                if (e3) errs.push(e3);
                if (errs.length === 0) {
                    const va = vol(a), vb = vol(b), vc = vol(c);
                    if (peak) {
                        if (vb <= va) {
                            errs.push(
                                `Volume do Cluster <b>#${i}</b> (<b>${vb}</b>) `
                                + `precisa ser MAIOR que o do anterior `
                                + `(#${i - 1}, ${va}), mas nao e. Sem o pico `
                                + `de volume no meio nao e ${name}.`);
                        }
                        if (vb <= vc) {
                            errs.push(
                                `Volume do Cluster <b>#${i}</b> (<b>${vb}</b>) `
                                + `precisa ser MAIOR que o do posterior `
                                + `(#${i + 1}, ${vc}), mas nao e. Sem o pico `
                                + `de volume no meio nao e ${name}.`);
                        }
                    } else {
                        if (vb >= va) {
                            errs.push(
                                `Volume do Cluster <b>#${i}</b> (<b>${vb}</b>) `
                                + `precisa ser MENOR que o do anterior `
                                + `(#${i - 1}, ${va}), mas nao e. Sem o vale `
                                + `de volume no meio nao e ${name}.`);
                        }
                        if (vb >= vc) {
                            errs.push(
                                `Volume do Cluster <b>#${i}</b> (<b>${vb}</b>) `
                                + `precisa ser MENOR que o do posterior `
                                + `(#${i + 1}, ${vc}), mas nao e. Sem o vale `
                                + `de volume no meio nao e ${name}.`);
                        }
                    }
                }
                return errs.length === 0 ? null : errs;
            },
            successMsg(i) {
                const ctx = peak
                    ? `o <b>PICO</b> de volume (maior que os dois vizinhos). `
                      + `Indica climax de atividade no meio da sequencia.`
                    : `o <b>VALE</b> de volume (menor que os dois vizinhos). `
                      + `Indica pausa momentanea no meio da sequencia de `
                      + `${dirLabel.toLowerCase()}.`;
                return `Cluster <b>#${i}</b> e um <b>${name}</b>: os 3 clusters `
                    + `(anterior, clicado, posterior) sao de <b>${dirLabel}</b>, `
                    + `e o clicado tem ${ctx}`;
            },
        };
    }

    // ---------- Multi-cluster validators (4 cliques) ----------
    function checkConsecutive(sel) {
        const [a, b, c, d] = sel;
        const gaps = [];
        if (b !== a + 1) gaps.push(`entre Cluster #${a} e Cluster #${b}`);
        if (c !== b + 1) gaps.push(`entre Cluster #${b} e Cluster #${c}`);
        if (d !== c + 1) gaps.push(`entre Cluster #${c} e Cluster #${d}`);
        if (gaps.length === 0) return null;
        return '<b>Os 4 clusters precisam ser CONSECUTIVOS</b> (sem buracos '
            + 'entre eles).<br>Falta(m) cluster(s) ' + gaps.join(', ') + '.';
    }

    // Padrao generico de 4 clusters consecutivos. rules = array de 4 regras:
    // { dir: 1|-1, role: string, volGtPrev: bool, pocZone: 'notTop'|'notBottom' }
    // pocZone (opcional): exige que o POC esteja fora do terco top ou bottom
    //   do cluster (usado no Quebra Topo/Fundo).
    // Retorna null se acerto, array de mensagens se erro.
    function validateFourPattern(sel, clusters, rules, patternName) {
        sel = sel.slice().sort((x, y) => x - y);
        const cons = checkConsecutive(sel);
        if (cons) return [cons];
        const errs = [];
        const idxs = sel;
        for (let k = 0; k < 4; k++) {
            const cl = clusters[idxs[k]];
            const rule = rules[k];
            const e = checkDir(cl, rule.dir, idxs[k], rule.role);
            if (e) errs.push(e);
        }
        // Checa volume nas posicoes marcadas
        if (errs.length === 0) {
            for (let k = 1; k < 4; k++) {
                const rule = rules[k];
                if (!rule.volGtPrev) continue;
                const cur = clusters[idxs[k]];
                const prev = clusters[idxs[k - 1]];
                const e = checkVolGreater(
                    cur, prev, idxs[k], idxs[k - 1],
                    `Sem o <b>aumento</b> de volume aqui, o padrao nao e um ${patternName}.`);
                if (e) errs.push(e);
            }
        }
        // Checa zona da POC (terco alto/medio/baixo do cluster)
        if (errs.length === 0) {
            for (let k = 0; k < 4; k++) {
                const rule = rules[k];
                if (!rule.pocZone) continue;
                const cl = clusters[idxs[k]];
                const e = checkPocZone(cl, idxs[k], rule.pocZone, rule.role);
                if (e) errs.push(e);
            }
        }
        return errs.length === 0 ? null : errs;
    }

    // Verifica se o POC do cluster esta na zona esperada:
    // - 'notTop': POC deve estar no terco do MEIO ou no terco de BAIXO
    //   (usado no cluster de venda do Quebra Topo)
    // - 'notBottom': POC deve estar no terco do MEIO ou no terco de CIMA
    //   (usado no cluster de compra do Quebra Fundo)
    function checkPocZone(cl, idx, zone, role) {
        const hi = cl.high, lo = cl.low, poc = cl.poc;
        if (hi == null || lo == null || poc == null) return null;
        const range = hi - lo;
        if (range <= 0) return null;
        const ratio = (poc - lo) / range;  // 0 = low, 1 = high
        if (zone === 'notTop' && ratio > 2 / 3) {
            return `Cluster <b>#${idx}</b> (${role}): a POC (Ponto de `
                + `Controle = nivel com mais volume) esta no <b>terco de `
                + `CIMA</b> do cluster. A regra exige que a POC esteja no `
                + `terco do MEIO ou no terco de BAIXO. POC = ${poc.toFixed(2)}, `
                + `range = ${lo.toFixed(2)} a ${hi.toFixed(2)}.`;
        }
        if (zone === 'notBottom' && ratio < 1 / 3) {
            return `Cluster <b>#${idx}</b> (${role}): a POC (Ponto de `
                + `Controle = nivel com mais volume) esta no <b>terco de `
                + `BAIXO</b> do cluster. A regra exige que a POC esteja no `
                + `terco do MEIO ou no terco de CIMA. POC = ${poc.toFixed(2)}, `
                + `range = ${lo.toFixed(2)} a ${hi.toFixed(2)}.`;
        }
        return null;
    }

    // ---------- Registro dos 12 tipos ----------
    const EXERCISE_TYPES = {
        ec: makeDoubleValidator({
            dir: 1, volRel: 'gt',
            name: 'Excesso de Compra (EC)',
            patternKey: 'ec',
            dirLabel: 'Compra',
        }),
        ac: makeDoubleValidator({
            dir: 1, volRel: 'lt',
            name: 'Ausencia de Compra (AC)',
            patternKey: 'ac',
            dirLabel: 'Compra',
        }),
        ev: makeDoubleValidator({
            dir: -1, volRel: 'gt',
            name: 'Excesso de Venda (EV)',
            patternKey: 'ev',
            dirLabel: 'Venda',
        }),
        av: makeDoubleValidator({
            dir: -1, volRel: 'lt',
            name: 'Ausencia de Venda (AV)',
            patternKey: 'av',
            dirLabel: 'Venda',
        }),
        pc: makeTripleValidator({
            dir: 1, peak: true,
            name: 'Progressao de Compra (P.C)',
            patternKey: 'pc',
            dirLabel: 'Compra',
        }),
        rc: makeTripleValidator({
            dir: 1, peak: false,
            name: 'Regressao de Compra (R.C)',
            patternKey: 'rc',
            dirLabel: 'Compra',
        }),
        pv: makeTripleValidator({
            dir: -1, peak: true,
            name: 'Progressao de Venda (P.V)',
            patternKey: 'pv',
            dirLabel: 'Venda',
        }),
        rv: makeTripleValidator({
            dir: -1, peak: false,
            name: 'Regressao de Venda (R.V)',
            patternKey: 'rv',
            dirLabel: 'Venda',
        }),
        // ---------- 4 cliques ----------
        ex_sai_topo: {
            selections: 4,
            patternKey: 'ex_sai_topo',
            shortLabel: 'Excesso que Sai no Topo (EX.SAI Topo)',
            findAll(clusters) {
                const out = [];
                for (let i = 3; i < clusters.length; i++) {
                    const c3 = clusters[i - 3], c2 = clusters[i - 2];
                    const c1 = clusters[i - 1], c0 = clusters[i];
                    if ((c3.delta || 0) > 0 && (c2.delta || 0) > 0
                        && vol(c2) > vol(c3)
                        && (c1.delta || 0) < 0 && (c0.delta || 0) < 0) {
                        out.push({ start: i - 3, end: i });
                    }
                }
                return out;
            },
            validate(sel, clusters) {
                return validateFourPattern(sel, clusters, [
                    { dir: 1, role: '1o, base do padrao', volGtPrev: false },
                    { dir: 1, role: '2o, PICO (compra com volume maior)',
                      volGtPrev: true },
                    { dir: -1, role: '3o, primeira venda da reversao',
                      volGtPrev: false },
                    { dir: -1, role: '4o, CONFIRMACAO da reversao',
                      volGtPrev: false },
                ], 'Excesso que Sai no Topo (EX.SAI Topo)');
            },
            successMsg() {
                return 'Parabens, <b>Excesso que Sai no Topo (EX.SAI Topo)</b> '
                    + 'correto! Os 4 clusters bateram com a regra: '
                    + 'Compra + Compra com Volume Maior + Venda + Venda. '
                    + 'Esse padrao indica <b>exaustao compradora</b>: os '
                    + 'compradores fizeram um ultimo esforco (EC no 2o '
                    + 'cluster) e os vendedores assumiram o controle.';
            },
        },
        ex_sai_fundo: {
            selections: 4,
            patternKey: 'ex_sai_fundo',
            shortLabel: 'Excesso que Sai no Fundo (EX.SAI Fundo)',
            findAll(clusters) {
                const out = [];
                for (let i = 3; i < clusters.length; i++) {
                    const c3 = clusters[i - 3], c2 = clusters[i - 2];
                    const c1 = clusters[i - 1], c0 = clusters[i];
                    if ((c3.delta || 0) < 0 && (c2.delta || 0) < 0
                        && vol(c2) > vol(c3)
                        && (c1.delta || 0) > 0 && (c0.delta || 0) > 0) {
                        out.push({ start: i - 3, end: i });
                    }
                }
                return out;
            },
            validate(sel, clusters) {
                return validateFourPattern(sel, clusters, [
                    { dir: -1, role: '1o, base do padrao', volGtPrev: false },
                    { dir: -1, role: '2o, VALE (venda com volume maior)',
                      volGtPrev: true },
                    { dir: 1, role: '3o, primeira compra da reversao',
                      volGtPrev: false },
                    { dir: 1, role: '4o, CONFIRMACAO da reversao',
                      volGtPrev: false },
                ], 'Excesso que Sai no Fundo (EX.SAI Fundo)');
            },
            successMsg() {
                return 'Parabens, <b>Excesso que Sai no Fundo (EX.SAI Fundo)</b> '
                    + 'correto! Os 4 clusters bateram com a regra: '
                    + 'Venda + Venda com Volume Maior + Compra + Compra. '
                    + 'Esse padrao indica <b>exaustao vendedora</b>: os '
                    + 'vendedores fizeram um ultimo esforco (EV no 2o '
                    + 'cluster) e os compradores assumiram o controle.';
            },
        },
        quebra_topo: {
            selections: 4,
            patternKey: 'quebra_topo',
            shortLabel: 'Quebra de um Cluster no Topo',
            findAll(clusters) {
                const out = [];
                for (let i = 3; i < clusters.length; i++) {
                    const c3 = clusters[i - 3], c2 = clusters[i - 2];
                    const c1 = clusters[i - 1], c0 = clusters[i];
                    if (!(c3.delta > 0 && c2.delta > 0
                          && c1.delta > 0 && vol(c1) > vol(c2)
                          && c0.delta < 0)) continue;
                    // POC do cluster de venda (c0) NAO pode estar no terco
                    // de cima do range do cluster
                    const range = c0.high - c0.low;
                    if (range <= 0) continue;
                    const ratio = (c0.poc - c0.low) / range;
                    if (ratio > 2 / 3) continue;
                    out.push({ start: i - 3, end: i });
                }
                return out;
            },
            validate(sel, clusters) {
                return validateFourPattern(sel, clusters, [
                    { dir: 1, role: '1o, base da tendencia de compra',
                      volGtPrev: false },
                    { dir: 1, role: '2o, segunda compra',
                      volGtPrev: false },
                    { dir: 1, role: '3o, Excesso de Compra (EC, vol maior)',
                      volGtPrev: true },
                    { dir: -1, role: '4o, QUEBRA (venda apos o EC)',
                      volGtPrev: false, pocZone: 'notTop' },
                ], 'Quebra de um Cluster no Topo');
            },
            successMsg() {
                return 'Parabens, <b>Quebra de um Cluster no Topo</b> correta! '
                    + 'Os 4 clusters bateram com as regras: '
                    + '3 Compras consecutivas, a 3a com Volume MAIOR que a 2a '
                    + '(Excesso de Compra - EC, pico do movimento), seguidas '
                    + 'de uma Venda cuja POC (nivel com mais volume) esta no '
                    + 'terco do MEIO ou no terco de BAIXO. '
                    + 'Isso indica quebra forte da tendencia de compra: a '
                    + 'venda com a POC baixa mostra que os vendedores '
                    + 'absorveram o excesso comprador e assumiram o controle.';
            },
        },
        quebra_fundo: {
            selections: 4,
            patternKey: 'quebra_fundo',
            shortLabel: 'Quebra de um Cluster no Fundo',
            findAll(clusters) {
                const out = [];
                for (let i = 3; i < clusters.length; i++) {
                    const c3 = clusters[i - 3], c2 = clusters[i - 2];
                    const c1 = clusters[i - 1], c0 = clusters[i];
                    if (!(c3.delta < 0 && c2.delta < 0
                          && c1.delta < 0 && vol(c1) > vol(c2)
                          && c0.delta > 0)) continue;
                    // POC do cluster de compra (c0) NAO pode estar no terco
                    // de baixo do range do cluster
                    const range = c0.high - c0.low;
                    if (range <= 0) continue;
                    const ratio = (c0.poc - c0.low) / range;
                    if (ratio < 1 / 3) continue;
                    out.push({ start: i - 3, end: i });
                }
                return out;
            },
            validate(sel, clusters) {
                return validateFourPattern(sel, clusters, [
                    { dir: -1, role: '1o, base da tendencia de venda',
                      volGtPrev: false },
                    { dir: -1, role: '2o, segunda venda',
                      volGtPrev: false },
                    { dir: -1, role: '3o, Excesso de Venda (EV, vol maior)',
                      volGtPrev: true },
                    { dir: 1, role: '4o, QUEBRA (compra apos o EV)',
                      volGtPrev: false, pocZone: 'notBottom' },
                ], 'Quebra de um Cluster no Fundo');
            },
            successMsg() {
                return 'Parabens, <b>Quebra de um Cluster no Fundo</b> correta! '
                    + 'Os 4 clusters bateram com as regras: '
                    + '3 Vendas consecutivas, a 3a com Volume MAIOR que a 2a '
                    + '(Excesso de Venda - EV, pico do movimento), seguidas '
                    + 'de uma Compra cuja POC (nivel com mais volume) esta no '
                    + 'terco do MEIO ou no terco de CIMA. '
                    + 'Isso indica quebra forte da tendencia de venda: a '
                    + 'compra com a POC alta mostra que os compradores '
                    + 'absorveram o excesso vendedor e assumiram o controle.';
            },
        },
    };

    // ---------- Exercise module ----------
    const Exercise = {
        lesson: null,
        lessonId: null,
        currentDataset: null,
        currentVariantIdx: 0,
        type: null,      // EXERCISE_TYPES[key]
        typeKey: 'ex_sai_topo',
        _history: [],
        _currentPattern: [],  // indices ou pairs do padrao atual

        init(lesson, lessonId) {
            this.lesson = lesson;
            this.lessonId = lessonId;
            this.typeKey = lesson.exercise_type || 'ex_sai_topo';
            this.type = EXERCISE_TYPES[this.typeKey] || EXERCISE_TYPES.ex_sai_topo;
            this._history = [];
            if (!Array.isArray(lesson.clusters)) lesson.clusters = [];
            const pb = document.querySelector('.player-bar');
            if (pb) pb.style.display = 'none';
            Viewer.init(lesson);
            Viewer.onClusterClick = (idx) => this._onClick(idx);
            this._buildUI();
            requestAnimationFrame(() => {
                Viewer.resize();
                this.loadRandomDataset();
            });
        },

        get maxSelections() {
            return this.type ? this.type.selections : 4;
        },

        _buildUI() {
            const area = document.getElementById('narration-area');
            if (!area) return;
            const ns = document.getElementById('no-selection');
            if (ns) ns.style.display = 'none';
            const cd = document.getElementById('cluster-details');
            if (cd) cd.style.display = 'none';
            const total = this.maxSelections;
            area.innerHTML = `
                <div class="exercise-panel">
                    <div class="ex-instructions" id="ex-instructions"></div>
                    <div class="ex-config">
                        <label>Passo do Preco / Delta Criterio:</label>
                        <div class="ex-presets" id="ex-presets"></div>
                    </div>
                    <div class="ex-status" id="ex-status">
                        <div class="ex-day-label" id="ex-day-label"></div>
                        <div class="ex-progress" id="ex-progress">
                            Clusters selecionados:
                            <span id="ex-count">0</span>/<span id="ex-max">${total}</span>
                        </div>
                    </div>
                    <div class="ex-hint">
                        Dicas de navegacao:<br>
                        - Arraste o grafico para mover entre os clusters do dia.<br>
                        - Roda do mouse (Wheel): ajusta o zoom Vertical (V).<br>
                        - Shift + Roda do mouse: ajusta a largura dos clusters
                          (zoom Horizontal H).<br>
                        - Duplo clique no grafico: reseta o zoom.<br>
                        - Botao no canto superior direito do grafico: Tela Cheia
                          (ESC para sair).
                    </div>
                    <div class="ex-feedback" id="ex-feedback"></div>
                    <div class="ex-buttons">
                        <button class="ex-btn" id="ex-clear">
                            Limpar Selecao
                        </button>
                        <button class="ex-btn ex-btn-primary" id="ex-next"
                                style="display:none;">
                            Localizar Mais Um
                        </button>
                        <button class="ex-btn" id="ex-skip">
                            Trocar de Dia
                        </button>
                    </div>
                </div>
            `;
            document.getElementById('ex-clear').addEventListener('click',
                () => this._clearSelection());
            document.getElementById('ex-next').addEventListener('click',
                () => this._continueSameDay());
            document.getElementById('ex-skip').addEventListener('click',
                () => this.loadRandomDataset());
            const instrText = this.lesson.instructions
                || `Clique no(s) cluster(s) que formam um(a) ${this.type.shortLabel}.`;
            document.getElementById('ex-instructions').textContent = instrText;
            const pb = document.querySelector('.player-bar');
            if (pb) pb.style.display = 'none';
        },

        _getVariants(dataset) {
            if (dataset.variants && dataset.variants.length > 0) {
                return dataset.variants;
            }
            return [{
                step: this.lesson.price_step || 0.150,
                delta: 1500,
                label: 'Padrao',
                clusters: dataset.clusters || [],
                patterns: dataset.patterns || {},
            }];
        },

        loadRandomDataset() {
            const datasets = this.lesson.datasets || [];
            if (datasets.length === 0) {
                this._showFeedback('error',
                    'Nenhum dataset disponivel nesta aula.');
                return;
            }
            if (this._history.length >= datasets.length) {
                this._history = [];
            }
            let idx;
            do {
                idx = Math.floor(Math.random() * datasets.length);
            } while (this._history.indexOf(idx) >= 0
                     && this._history.length < datasets.length);
            this._history.push(idx);
            this.currentDataset = datasets[idx];
            this._datasetIdx = idx;
            const variants = this._getVariants(this.currentDataset);
            const defIdx = variants.findIndex(v =>
                Math.abs(v.step - 0.150) < 0.0001 && v.delta === 1500);
            if (defIdx >= 0) {
                this.currentVariantIdx = defIdx;
            } else if (this.currentVariantIdx >= variants.length) {
                let bestIdx = 0;
                let bestDist = Infinity;
                variants.forEach((v, i) => {
                    const d = Math.abs(v.step - 0.150);
                    if (d < bestDist) { bestDist = d; bestIdx = i; }
                });
                this.currentVariantIdx = bestIdx;
            }
            this._loadCurrentVariant();
            this._renderVariantPicker();
            const dayLbl = document.getElementById('ex-day-label');
            if (dayLbl) {
                dayLbl.textContent = this.currentDataset.day_label
                    || `Dia #${idx + 1}`;
            }
        },

        _renderVariantPicker() {
            const box = document.getElementById('ex-presets');
            if (!box) return;
            const variants = this._getVariants(this.currentDataset);
            box.innerHTML = '';
            variants.forEach((v, i) => {
                const b = document.createElement('button');
                b.className = 'ex-preset-btn';
                if (i === this.currentVariantIdx) b.classList.add('active');
                const isDefault = Math.abs(v.step - 0.150) < 0.0001
                    && v.delta === 1500;
                b.innerHTML = `<span class="ex-preset-vals">`
                    + `${v.step.toFixed(3)} / ${v.delta}</span>`
                    + (isDefault
                        ? `<span class="ex-preset-tag">Padrao XAUUSDm</span>`
                        : '');
                b.addEventListener('click', () => this._selectVariant(i));
                box.appendChild(b);
            });
        },

        _selectVariant(idx) {
            const variants = this._getVariants(this.currentDataset);
            if (idx < 0 || idx >= variants.length) return;
            if (idx === this.currentVariantIdx) return;
            this.currentVariantIdx = idx;
            this._loadCurrentVariant();
            this._renderVariantPicker();
        },

        _loadCurrentVariant() {
            const variants = this._getVariants(this.currentDataset);
            const variant = variants[this.currentVariantIdx] || variants[0];
            const filterStr = this.lesson.hide_markers || '';
            const filter = filterStr
                ? filterStr.split(',').map(s => s.trim().toUpperCase())
                    .filter(Boolean)
                : null;
            this.lesson.price_step = variant.step;
            // Resolve patterns: usa variant.patterns[key] se existir, senao
            // deriva do type.findAll(). valid_pairs fica como compat pra
            // ex_sai_topo em JSONs antigos.
            const patterns = variant.patterns || {};
            const key = this.type.patternKey;
            let pattern = patterns[key];
            if (!Array.isArray(pattern)) {
                pattern = this.type.findAll(variant.clusters);
            }
            if (key === 'ex_sai_topo' && (!pattern || pattern.length === 0)
                && Array.isArray(variant.valid_pairs)) {
                // compat JSONs antigos
                pattern = variant.valid_pairs.map(p => ({
                    start: p.peak - 1, end: p.confirm
                }));
            }
            this._currentPattern = pattern || [];
            Viewer.loadExerciseClusters(variant.clusters, filter);
            this._clearSelection();
            document.getElementById('ex-feedback').innerHTML = '';
            document.getElementById('ex-feedback').className = 'ex-feedback';
            document.getElementById('ex-next').style.display = 'none';
            // Atualiza o max de cliques no status
            const maxEl = document.getElementById('ex-max');
            if (maxEl) maxEl.textContent = String(this.maxSelections);
        },

        _onClick(idx) {
            const fb = document.getElementById('ex-feedback');
            if (Viewer.isExerciseUsed(idx)) {
                this._showFeedback('error',
                    `Esse Cluster ja foi selecionado num acerto anterior. `
                    + `Encontre OUTRO(S) cluster(s) que formem um(a) `
                    + `${this.type.shortLabel}.`);
                return;
            }
            if (fb && fb.classList.contains('ex-success')) return;
            const sel = Viewer.exerciseSelected;
            if (sel.length >= this.maxSelections) return;
            Viewer.addExerciseSelection(idx);
            this._updateCount();
            if (Viewer.exerciseSelected.length === this.maxSelections) {
                this._validate();
            }
        },

        _continueSameDay() {
            Viewer.clearExerciseSelection();
            this._updateCount();
            document.getElementById('ex-feedback').innerHTML = '';
            document.getElementById('ex-feedback').className = 'ex-feedback';
            document.getElementById('ex-next').style.display = 'none';
            this._hideFeedbackPopup();
        },

        _updateCount() {
            const el = document.getElementById('ex-count');
            if (el) el.textContent = String(Viewer.exerciseSelected.length);
        },

        _clearSelection() {
            Viewer.clearExerciseSelection();
            this._updateCount();
            document.getElementById('ex-feedback').innerHTML = '';
            document.getElementById('ex-feedback').className = 'ex-feedback';
            document.getElementById('ex-next').style.display = 'none';
            this._hideFeedbackPopup();
        },

        _countRemaining() {
            const pattern = this._currentPattern || [];
            if (pattern.length === 0) return 0;
            let remaining = 0;
            // Padroes multi-cluster sempre cobrem 4 clusters consecutivos.
            // Deriva [s, e] = [endCluster - 3, endCluster] a partir do
            // marcador final (end/confirm/break) para funcionar uniforme
            // em EX.SAI Topo/Fundo ({peak, confirm}), EX.SAI Fundo
            // ({valley, confirm}), Quebra Topo ({peak, break}) e Quebra
            // Fundo ({valley, break}). Formato antigo {start, end} tambem
            // funciona como fallback direto.
            for (const p of pattern) {
                if (typeof p === 'number') {
                    if (!Viewer.isExerciseUsed(p)) remaining++;
                } else if (p && typeof p === 'object') {
                    let s, e;
                    if (p.start != null && p.end != null) {
                        s = p.start;
                        e = p.end;
                    } else {
                        // Pega o indice FINAL do padrao e assume 4 clusters
                        const endIdx = (p.confirm != null) ? p.confirm
                            : (p.break != null ? p.break
                                : (p.end != null ? p.end : null));
                        if (endIdx == null) continue;
                        e = endIdx;
                        s = endIdx - 3;
                    }
                    let allFree = true;
                    for (let i = s; i <= e; i++) {
                        if (Viewer.isExerciseUsed(i)) {
                            allFree = false;
                            break;
                        }
                    }
                    if (allFree) remaining++;
                }
            }
            return remaining;
        },

        _validate() {
            const sel = Viewer.exerciseSelected.slice().sort((x, y) => x - y);
            if (sel.length !== this.maxSelections) return;
            const clusters = this.lesson.clusters;
            const errs = this.type.validate(sel, clusters);
            if (errs === null) {
                // Sucesso - marca todos os clusters da selecao como usados
                Viewer.addExerciseUsed(sel);
                const remaining = this._countRemaining();
                const shortLbl = this.type.shortLabel;
                const remainMsg = remaining > 0
                    ? ` Restam <b>${remaining}</b> ${shortLbl} nesse dia.`
                    : ` <b>Todos os ${shortLbl} desse dia foram encontrados!</b>`;
                const successSpecific = this.type.successMsg(sel[0]);
                this._showFancyFeedback(true, shortLbl, successSpecific, remainMsg);
                document.getElementById('ex-next').style.display = '';
                this._saveProgress(true);
            } else {
                this._showFancyFeedback(false, this.type.shortLabel,
                    errs.join('<br><br>'), '');
                this._saveProgress(false);
            }
        },

        _showFancyFeedback(isRight, shortLbl, bodyText, remainMsg) {
            // Sidebar feedback (backup caso popup seja fechado)
            const fb = document.getElementById('ex-feedback');
            if (fb) {
                fb.className = 'ex-feedback ex-' + (isRight ? 'success' : 'error');
                fb.innerHTML = bodyText + (remainMsg ? '<br><br>' + remainMsg : '');
            }
            if (!window.FancyPopup) return;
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
                    <p class="f-why">${bodyText}</p>
                    ${remainMsg ? `<p class="f-why f-correct-ribbon"
                        style="text-align:center;color:var(--accent);">
                        ${remainMsg}</p>` : ''}
                `;
            } else {
                body = `
                    <div class="f-icon-wrap f-err">
                        <div class="f-thumb f-thumb-down">&#128078;</div>
                    </div>
                    <h3>Voce errou</h3>
                    <p class="f-picked">Nao e um(a) <b>${this._esc(shortLbl)}</b>.</p>
                    <p class="f-why f-why-wrong">${bodyText}</p>
                `;
            }
            FancyPopup.show({
                kind: isRight ? 'success' : 'error',
                placement: 'side',
                title: isRight ? 'Acertou!' : 'Errou',
                bodyHTML: body,
                closable: true,
                shareContext: {
                    title: 'Compartilhar resultado do exercicio',
                    preview: isRight
                        ? `Acabei de identificar um(a) ${shortLbl} no Faculdade Trader! 🎯`
                        : `Errei um exercicio de ${shortLbl}, mas ja vi o motivo. Vou tentar de novo! 💪`,
                },
                okText: isRight
                    ? (document.getElementById('ex-next')
                        ? 'Localizar mais um' : 'Fechar')
                    : 'Tentar novamente',
                onOk: () => {
                    FancyPopup.hide();
                    if (isRight) {
                        // Executa a acao de 'Localizar mais um' diretamente
                        // (fullscreen esconde o botao do sidebar, entao o
                        // popup tem que fazer o trabalho). Se nao tem mais
                        // locais validos no dia, apenas limpa a selecao.
                        this._continueSameDay();
                    } else {
                        // Limpa selecao pro user tentar de novo
                        this._clearSelection();
                    }
                },
            });
        },

        _esc(s) {
            const d = document.createElement('div');
            d.textContent = s == null ? '' : String(s);
            return d.innerHTML;
        },

        _showFeedback(kind, msg) {
            const fb = document.getElementById('ex-feedback');
            if (fb) {
                fb.className = 'ex-feedback ex-' + kind;
                fb.innerHTML = msg;
            }
            const pop = document.getElementById('ex-feedback-popup');
            const popBody = document.getElementById('ex-popup-body');
            if (pop && popBody) {
                // Decide se popup vai no topo ou no fundo do canvas-wrap
                // pra nao cobrir os clusters selecionados: calcula o Y
                // medio da selecao e compara com o meio do canvas.
                let atBottom = false;
                try {
                    const sel = Viewer.exerciseSelected || [];
                    const bounds = Viewer._clusterBounds || [];
                    const canvas = Viewer.canvas;
                    if (sel.length > 0 && bounds.length > 0 && canvas) {
                        const ys = [];
                        for (const i of sel) {
                            const b = bounds.find(x => x.idx === i);
                            if (b) ys.push(b.y + b.h / 2);
                        }
                        if (ys.length > 0) {
                            const avgY = ys.reduce((a, v) => a + v, 0) / ys.length;
                            const rect = canvas.getBoundingClientRect();
                            // Se a selecao esta na metade de cima, joga
                            // o popup pra baixo (e vice-versa).
                            atBottom = avgY < rect.height / 2;
                        }
                    }
                } catch (_e) {}
                pop.className = 'ex-feedback-popup show ex-' + kind
                    + (atBottom ? ' at-bottom' : '');
                // Reseta posicao customizada ao abrir um novo popup (pra
                // auto-posicionamento funcionar). User pode arrastar depois.
                pop.style.left = '';
                pop.style.top = '';
                pop.style.right = '';
                pop.style.bottom = '';
                pop.style.transform = '';
                popBody.innerHTML = msg;
                if (!pop._closeBound) {
                    pop._closeBound = true;
                    const closeBtn = document.getElementById('ex-popup-close');
                    if (closeBtn) {
                        closeBtn.addEventListener('click', () => {
                            pop.classList.remove('show');
                        });
                    }
                    this._makePopupDraggable(pop);
                }
            }
        },

        _makePopupDraggable(pop) {
            // Drag via mousedown em qualquer area do popup que NAO seja:
            // botao X, textarea, input, link, ou scrollbar.
            let drag = null;
            const onDown = (e) => {
                if (e.button !== 0) return;
                // Ignora clicks em controles
                const t = e.target;
                if (t.closest('.ex-popup-close')) return;
                if (['INPUT', 'TEXTAREA', 'BUTTON', 'A', 'SELECT']
                    .indexOf(t.tagName) >= 0) return;
                const parent = pop.offsetParent || document.body;
                const pRect = parent.getBoundingClientRect();
                const rect = pop.getBoundingClientRect();
                // Trava posicao atual em left/top (remove center-transform)
                pop.classList.remove('at-bottom');
                pop.style.left = (rect.left - pRect.left) + 'px';
                pop.style.top = (rect.top - pRect.top) + 'px';
                pop.style.right = 'auto';
                pop.style.bottom = 'auto';
                pop.style.transform = 'none';
                drag = {
                    offsetX: e.clientX - rect.left,
                    offsetY: e.clientY - rect.top,
                    parentLeft: pRect.left,
                    parentTop: pRect.top,
                    parentW: pRect.width,
                    parentH: pRect.height,
                };
                pop.style.cursor = 'grabbing';
                e.preventDefault();
            };
            const onMove = (e) => {
                if (!drag) return;
                let nx = e.clientX - drag.offsetX - drag.parentLeft;
                let ny = e.clientY - drag.offsetY - drag.parentTop;
                // Clampa dentro do parent pra nao sumir da tela
                const w = pop.offsetWidth, h = pop.offsetHeight;
                nx = Math.max(0, Math.min(drag.parentW - w, nx));
                ny = Math.max(0, Math.min(drag.parentH - h, ny));
                pop.style.left = nx + 'px';
                pop.style.top = ny + 'px';
            };
            const onUp = () => {
                if (drag) {
                    drag = null;
                    pop.style.cursor = '';
                }
            };
            pop.addEventListener('mousedown', onDown);
            window.addEventListener('mousemove', onMove);
            window.addEventListener('mouseup', onUp);
        },

        _hideFeedbackPopup() {
            const pop = document.getElementById('ex-feedback-popup');
            if (pop) pop.classList.remove('show');
        },

        _saveProgress(success) {
            try {
                const PROG_KEY = 'fac_trader_progress_v1';
                const raw = localStorage.getItem(PROG_KEY) || '{}';
                const prog = JSON.parse(raw);
                if (!prog[this.lessonId]) prog[this.lessonId] = {};
                prog[this.lessonId].viewed = true;
                if (!prog[this.lessonId].exercise_stats) {
                    prog[this.lessonId].exercise_stats = { ok: 0, wrong: 0 };
                }
                if (success) {
                    prog[this.lessonId].exercise_stats.ok++;
                    prog[this.lessonId].completed = true;
                } else {
                    prog[this.lessonId].exercise_stats.wrong++;
                }
                localStorage.setItem(PROG_KEY, JSON.stringify(prog));
            } catch {}
        },
    };

    window.Exercise = Exercise;
    window.EXERCISE_TYPES = EXERCISE_TYPES;  // util pra debug
})();
