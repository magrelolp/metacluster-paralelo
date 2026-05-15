"""Gera dataset compartilhado de dias reais a partir de CSVs do MT5.

Roda o MESMO ClusterEngine que o Oraculo usa (super_terminal.py),
processa os ticks com 3 combinacoes de step/delta, detecta TODOS os
padroes que os exercicios usam (EC/AC/EV/AV, PC/RC/PV/RV,
EX.SAI Topo/Fundo, Quebra Um Cluster Topo/Fundo) e salva em
data/aulas/demo_dias_reais.json.

Esse arquivo e compartilhado por todos os exercicios via `data_ref` no
arquivo da aula individual em data/aulas/{lesson_id}.json. Evita
duplicar ~8MB de clusters por exercicio.

Uso:
    python gerar_aulas_csv.py XAUUSDm.csv
    python gerar_aulas_csv.py path/to/csvs/
    python gerar_aulas_csv.py XAUUSDm.csv --max-days 5
    python gerar_aulas_csv.py XAUUSDm.csv --append  (adiciona aos existentes)
"""
import os
import sys
import json
import argparse
from datetime import datetime, timezone

# Adiciona raiz do projeto pra importar engine
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import super_terminal  # noqa: E402
from super_terminal import ClusterEngine  # noqa: E402
from cluster_strategy import ClusterAnalyzer  # noqa: E402
from Morpheus import load_csv_ticks  # noqa: E402
from Oraculo import adapt_clusters  # noqa: E402

VARIANTS = [
    (0.075, 750),
    (0.150, 1500),
    (0.300, 3000),
]

# XAUUSDm: tick_size 0.001, point 0.001
XAU_TICK_SIZE = 0.001
XAU_POINT = 0.001

OUT_FILENAME = 'demo_dias_reais.json'


# ---------- Deteccao de padroes ----------
def _vol(cl):
    return cl['ask_vol'] + cl['bid_vol']


def detect_all_patterns(adapted):
    """Detecta TODOS os padroes num dataset adaptado.
    Retorna dict { 'ec': [...], 'ex_sai_topo': [...], etc } com as mesmas
    regras que Oraculo/cluster_strategy usam. Para o exercicio precisamos
    das localizacoes "raw" (antes da promocao EC->PC) porque o aluno
    identifica a regra crua."""
    n = len(adapted)
    out = {
        'ec': [], 'ac': [], 'ev': [], 'av': [],
        'pc': [], 'rc': [], 'pv': [], 'rv': [],
        'ex_sai_topo': [], 'ex_sai_fundo': [],
        'quebra_topo': [], 'quebra_fundo': [],
    }
    # EC/AC/EV/AV: 2 clusters consecutivos mesma direcao
    for i in range(1, n):
        cur = adapted[i]
        prev = adapted[i - 1]
        vc = _vol(cur)
        vp = _vol(prev)
        if cur['delta'] > 0 and prev['delta'] > 0:
            if vc > vp:
                out['ec'].append(i)
            elif vc < vp:
                out['ac'].append(i)
        elif cur['delta'] < 0 and prev['delta'] < 0:
            if vc > vp:
                out['ev'].append(i)
            elif vc < vp:
                out['av'].append(i)

    # PC/RC/PV/RV: 3 clusters consecutivos mesma direcao, meio = pico/vale
    for i in range(1, n - 1):
        a, b, c = adapted[i - 1], adapted[i], adapted[i + 1]
        va, vb, vc = _vol(a), _vol(b), _vol(c)
        if a['delta'] > 0 and b['delta'] > 0 and c['delta'] > 0:
            if vb > va and vb > vc:
                out['pc'].append(i)
            elif vb < va and vb < vc:
                out['rc'].append(i)
        elif a['delta'] < 0 and b['delta'] < 0 and c['delta'] < 0:
            if vb > va and vb > vc:
                out['pv'].append(i)
            elif vb < va and vb < vc:
                out['rv'].append(i)

    # EX.SAI Topo: 4 clusters [BUY, BUY+vol, SELL, SELL]
    # peak = i-2 (cluster que bate em marcador EX.TOPO), confirm = i
    for i in range(3, n):
        c3, c2, c1, c0 = adapted[i - 3], adapted[i - 2], adapted[i - 1], adapted[i]
        if (c3['delta'] > 0
                and c2['delta'] > 0 and _vol(c2) > _vol(c3)
                and c1['delta'] < 0
                and c0['delta'] < 0):
            out['ex_sai_topo'].append({'peak': i - 2, 'confirm': i})

    # EX.SAI Fundo: 4 clusters [SELL, SELL+vol, BUY, BUY]
    for i in range(3, n):
        c3, c2, c1, c0 = adapted[i - 3], adapted[i - 2], adapted[i - 1], adapted[i]
        if (c3['delta'] < 0
                and c2['delta'] < 0 and _vol(c2) > _vol(c3)
                and c1['delta'] > 0
                and c0['delta'] > 0):
            out['ex_sai_fundo'].append({'valley': i - 2, 'confirm': i})

    # Quebra Um Cluster Topo: 4 clusters [BUY, BUY, BUY+vol (EC em i-1), SELL]
    # Estrategia do Oraculo + regra adicional: POC do cluster de venda
    # (c0) NAO pode estar no terco de CIMA (precisa estar no meio ou fundo).
    for i in range(3, n):
        c3, c2, c1, c0 = adapted[i - 3], adapted[i - 2], adapted[i - 1], adapted[i]
        if not (c3['delta'] > 0
                and c2['delta'] > 0
                and c1['delta'] > 0 and _vol(c1) > _vol(c2)
                and c0['delta'] < 0):
            continue
        rng = c0['high'] - c0['low']
        if rng <= 0:
            continue
        ratio = (c0['poc'] - c0['low']) / rng
        if ratio > 2 / 3:  # POC no terco de CIMA -> reprova
            continue
        out['quebra_topo'].append({'peak': i - 1, 'break': i})

    # Quebra Um Cluster Fundo: mirror. POC do cluster de compra (c0) NAO
    # pode estar no terco de BAIXO.
    for i in range(3, n):
        c3, c2, c1, c0 = adapted[i - 3], adapted[i - 2], adapted[i - 1], adapted[i]
        if not (c3['delta'] < 0
                and c2['delta'] < 0
                and c1['delta'] < 0 and _vol(c1) > _vol(c2)
                and c0['delta'] > 0):
            continue
        rng = c0['high'] - c0['low']
        if rng <= 0:
            continue
        ratio = (c0['poc'] - c0['low']) / rng
        if ratio < 1 / 3:  # POC no terco de BAIXO -> reprova
            continue
        out['quebra_fundo'].append({'valley': i - 1, 'break': i})

    return out


def cluster_to_json(cl, idx):
    """Converte cluster engine -> formato JSON do exercicio."""
    levels = []
    for lv in cl.get('level_data', []):
        ask = int(lv.get('ask', 0))
        bid = int(lv.get('bid', 0))
        if ask + bid > 0:
            levels.append({
                'p': round(lv['price'], 3),
                'ask': ask,
                'bid': bid,
            })
    t_open = cl.get('t_open')
    if hasattr(t_open, 'strftime'):
        t_str = t_open.strftime('%Y-%m-%d %H:%M:%S')
    else:
        t_str = str(t_open)
    side = 1 if cl['delta'] >= 0 else -1
    return {
        'idx': idx,
        't': t_str,
        'side': side,
        'open': round(cl['open'], 3),
        'high': round(cl['high'], 3),
        'low': round(cl['low'], 3),
        'close': round(cl['close'], 3),
        'poc': round(cl['poc'], 3),
        'delta': cl['delta'],
        'ask': cl['ask_total'],
        'bid': cl['bid_total'],
        'count': cl['count'],
        'levels': levels,
        'markers': []
    }


def add_markers_from_analyzer(clusters_json, analyzer):
    """Marca EC/AC/EV/AV + PC/RC/PV/RV. O aluno nao ve os marcadores em
    modo exercicio (hide_markers), mas o JSON ja vem com eles pra reuso."""
    for idx, tp, pct in analyzer.exc_aus:
        if 0 <= idx < len(clusters_json):
            sign = '+' if pct >= 0 else ''
            clusters_json[idx]['markers'].append(f'{tp} {sign}{round(pct)}%')
    for idx, tp in analyzer.progressions:
        if 0 <= idx < len(clusters_json):
            clusters_json[idx]['markers'].append(tp)


def split_ticks_by_day(ticks):
    """Agrupa ticks por dia (UTC). Retorna [(date, slice), ...]."""
    if len(ticks) == 0:
        return []
    days = []
    current_day = None
    start = 0
    for i in range(len(ticks)):
        t = datetime.fromtimestamp(
            int(ticks[i]['time']), tz=timezone.utc).date()
        if current_day is None:
            current_day = t
        elif t != current_day:
            days.append((current_day, ticks[start:i]))
            current_day = t
            start = i
    days.append((current_day, ticks[start:]))
    return days


def process_variant(ticks, ps, dc):
    """Processa ticks com step/delta especificos.
    Retorna (engine_clusters, adapted_clusters) ou (None, None)."""
    super_terminal.CLUSTER_CRITERION = dc
    eng = ClusterEngine(tick_size=XAU_TICK_SIZE, point=XAU_POINT,
                        price_step=ps)
    eng.feed(ticks)
    if not eng.clusters:
        return None, None
    raw = list(eng.clusters)
    adapted = adapt_clusters(raw)
    return raw, adapted


def process_day(ticks, day_label):
    """Processa 1 dia de ticks pra gerar 3 variantes.
    Retorna dict do dataset ou None se nao teve cluster."""
    print(f'>> Dia {day_label}: {len(ticks)} ticks')
    variants = []
    for ps, dc in VARIANTS:
        raw, adapted = process_variant(ticks, ps, dc)
        if not adapted:
            print(f'   skip {ps}/{dc}: sem clusters')
            continue
        patterns = detect_all_patterns(adapted)
        # Dia "interessante" = tem pelo menos 1 padrao multi-cluster
        # (EX.SAI Topo/Fundo ou Quebra). EC/AC/EV/AV existem em quase
        # todo dia, entao nao servem de criterio de filtro.
        total_multi = (len(patterns['ex_sai_topo'])
                       + len(patterns['ex_sai_fundo'])
                       + len(patterns['quebra_topo'])
                       + len(patterns['quebra_fundo']))
        if total_multi == 0:
            print(f'   skip {ps}/{dc}: sem padrao multi-cluster')
            continue
        analyzer = ClusterAnalyzer(adapted)
        clusters_json = [cluster_to_json(cl, i) for i, cl in enumerate(raw)]
        add_markers_from_analyzer(clusters_json, analyzer)
        variants.append({
            'step': ps,
            'delta': dc,
            'label': f'Passo {ps:.3f} / Delta {dc}',
            'clusters': clusters_json,
            'patterns': patterns,
            # valid_pairs mantido por compat retroativa (so EX.SAI Topo)
            'valid_pairs': patterns['ex_sai_topo'],
        })
        counts = ', '.join(f'{k}={len(v)}' for k, v in patterns.items() if v)
        print(f'   {ps}/{dc}: {len(clusters_json)} clusters | {counts}')
    if not variants:
        return None
    return {
        'day_label': f'{day_label} - XAUUSDm',
        'variants': variants,
    }


def collect_csvs(args):
    paths = []
    for arg in args:
        if os.path.isdir(arg):
            for f in sorted(os.listdir(arg)):
                if f.lower().endswith('.csv'):
                    paths.append(os.path.join(arg, f))
        elif os.path.isfile(arg):
            paths.append(arg)
        else:
            print(f'aviso: {arg} nao existe')
    return paths


def main():
    p = argparse.ArgumentParser(
        description='Gera dataset compartilhado de dias reais '
                    '(todos os exercicios)')
    p.add_argument('paths', nargs='+',
                   help='CSV(s) ou pasta(s) com CSVs')
    p.add_argument('--max-days', type=int, default=10,
                   help='maximo de dias a processar (default 10)')
    p.add_argument('--append', action='store_true',
                   help='adiciona aos datasets existentes em vez de substituir')
    args = p.parse_args()

    paths = collect_csvs(args.paths)
    if not paths:
        print('Nenhum CSV encontrado.')
        sys.exit(1)

    new_datasets = []
    for csv_path in paths:
        if len(new_datasets) >= args.max_days:
            print(f'Atingiu max-days={args.max_days}, parando')
            break
        print(f'\n[CSV] {csv_path}')
        try:
            ticks = load_csv_ticks(csv_path)
        except Exception as e:
            print(f'   ERRO no load: {e}')
            continue
        if ticks is None or len(ticks) == 0:
            print('   vazio')
            continue
        print(f'   {len(ticks)} ticks no total')
        days = split_ticks_by_day(ticks)
        print(f'   dividido em {len(days)} dia(s)')
        for d_date, d_ticks in days:
            if len(new_datasets) >= args.max_days:
                break
            try:
                day = process_day(d_ticks, d_date.isoformat())
                if day:
                    new_datasets.append(day)
            except Exception as e:
                print(f'   ERRO no dia {d_date}: {e}')
                import traceback
                traceback.print_exc()

    if not new_datasets:
        print('\nNenhum dataset valido gerado.')
        sys.exit(1)

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'data', 'aulas', OUT_FILENAME)
    # Carrega ou cria lesson wrapper
    if os.path.exists(out_path):
        with open(out_path, 'r', encoding='utf-8') as f:
            lesson = json.load(f)
    else:
        lesson = {
            'id': 'demo_dias_reais',
            'title': 'Dataset compartilhado - dias reais XAUUSDm',
            'description': 'Usado por todos os exercicios via data_ref',
            'datasets': [],
        }
    if args.append:
        existing = lesson.get('datasets', [])
        lesson['datasets'] = existing + new_datasets
        print(f'\nAppend: {len(existing)} existentes + '
              f'{len(new_datasets)} novos = {len(lesson["datasets"])} total')
    else:
        lesson['datasets'] = new_datasets
        print(f'\nSubstituido: {len(new_datasets)} dataset(s)')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(lesson, f, indent=2, ensure_ascii=False)
    print(f'Salvo em: {out_path}')


if __name__ == '__main__':
    main()
