# Agente: Condicoes Combinadas OU (OR logico)

> Arquivo: Oraculo.py -> _eval_condition
> Definicao: _EXTRA_COND_TYPES no topo do arquivo
> Monkey-patch UI: _patched_rebuild_conditions_ui (injeta campo Min %)

## Visao geral

Tipos de condicao que implementam OR logico entre conceitos relacionados.
Util porque a lista de conditions da estrategia usa AND (todas precisam ser
verdadeiras). Para cenarios onde "qualquer uma das X serve", usar esses tipos.

## Motivacao

Exemplo: criar uma estrategia onde vale "AC E RC" dentro do mesmo cluster
falha porque um cluster nao pode ser AC e RC simultaneamente (RC tem
prioridade e REMOVE o AC via `_filter_ec_ev_to_progression`). Entao precisa
de OR para "AC ou RC".

## Os 8 tipos duplos (pair)

Cada tipo combina DOIS conceitos em OR logico:

### Por direcao (herdados do sistema antigo de promocao EC->PC)
- `EC ou PC` - excesso OU progressao de COMPRA
- `AC ou RC` - ausencia OU regressao de COMPRA
- `EV ou PV` - excesso OU progressao de VENDA
- `AV ou RV` - ausencia OU regressao de VENDA

### Por tipo (qualquer direcao)
- `EC ou EV` - qualquer EXCESSO (compra ou venda)
- `AC ou AV` - qualquer AUSENCIA
- `PC ou PV` - qualquer PROGRESSAO
- `RC ou RV` - qualquer REGRESSAO

## Os 2 tipos quadruplos (quad)

Combinam QUATRO conceitos em OR logico:

- `AC ou RC ou EC ou PC` - qualquer evento de COMPRA
- `AV ou RV ou EV ou PV` - qualquer evento de VENDA

## Sintaxe X/Y no campo Min %

Para permitir thresholds INDIVIDUAIS por elemento do OR, o campo `Min %`
aceita valores separados por `/`:

### Tipos duplos (2 thresholds)

Ordem: **primeiro tipo / segundo tipo** (segue o nome)

```
"36"       -> 36 para ambos (default)
"36/57"    -> primeiro tipo >= 36%, segundo tipo >= 57%
"/57"      -> primeiro = 0, segundo >= 57%
"36/"      -> primeiro >= 36, segundo = 0
```

Exemplo: `AC ou AV` com `Min %: 36/57` dispara se:
- AC >= 36% **OU**
- AV >= 57%

### Tipos quadruplos (4 thresholds)

Ordem: **a/b/c/d** seguindo o nome exato

- `AC ou RC ou EC ou PC` -> ordem: AC/RC/EC/PC
- `AV ou RV ou EV ou PV` -> ordem: AV/RV/EV/PV

```
"12/0/58/0"    -> AC>=12, RC presente, EC>=58, PC presente
"12/58/46/89"  -> 4 thresholds individuais
"46"           -> 46 para todos os 4
```

**Importante**: RC/RV/PC/PV **nao usam** min_pct (progressao/regressao nao
tem porcentagem). Os valores nas posicoes 2 e 4 sao apenas placeholders -
basta a presenca do evento.

## Logica de avaliacao

### Para tipos que misturam excesso/ausencia (EC/EV, AC/AV):
```python
for idx, tp, pct in self._analyzer.exc_aus:
    if idx == target and tp in pair:
        pct_rounded = round(abs(pct))
        if pct_rounded >= threshold_do_tp:
            return True
return False
```

### Para tipos que misturam progressao/regressao (PC/PV, RC/RV):
```python
for idx, tp in self._analyzer.progressions:
    if idx == target and tp in pair:
        return True  # sem min_pct
return False
```

### Para pares com tipos MISTOS (EC/PC, AC/RC, etc):
Checa os dois "lados" separadamente:
1. Procura em `exc_aus` pelo tipo de excesso/ausencia (com min_pct)
2. Procura em `progressions` pelo tipo de progressao/regressao (sem min_pct)
3. True se qualquer um dos dois bate

### Para tipos quadruplos:
Combina os 4 checks acima em um unico tipo, cada um com seu threshold.

## Parse do Min %

```python
mp_raw = cond.get('min_pct', 0) or 0
s = str(mp_raw).strip()
if '/' in s:
    parts = s.split('/')
    thresholds = [float(p) if p else 0.0 for p in parts]
else:
    v = float(s) if s else 0.0
    thresholds = [v] * n  # replica para todos
```

## Monkey-patch necessario no cluster_strategy.py

### 1. `_update_cond_min_pct`

O original faz `int(val)` e quebra com string `"36/57"`. Patch:
```python
def _patched_update_cond_min_pct(self, idx, val):
    s = str(val).strip()
    if '/' in s:
        self.current_conditions[idx]['min_pct'] = s  # salva string
    else:
        self.current_conditions[idx]['min_pct'] = int(s) if s else 0
```

### 2. `_rebuild_conditions_ui`

O original so mostra campo `Min %` para 4 tipos hardcoded
(EC/AC/EV/AV individuais). Os tipos combinados precisam de wrapper que
APOS o rebuild adiciona o campo se ainda nao existe.

Largura do campo:
- Tipos duplos: `width=6` (cabe "36/57")
- Tipos quadruplos: `width=14` (cabe "12/58/46/89")

Hint visual ao lado do campo:
- `(X/Y)` para duplos
- `(a/b/c/d)` para quadruplos

## Persistencia

- Se o valor e puro numero, salva como `int`
- Se contem `/`, salva como `str`
- JSON serializa ambos naturalmente
- Import/export funciona sem ajustes

## Performance

- O(n_events) por avaliacao, igual aos tipos originais EC/AV/etc
- Zero overhead adicional em relacao aos tipos simples
- Nenhum recalculo envolvido - apenas iteracao sobre listas do analyzer

## Regra de interacao com promocoes

As promocoes EC->PC, EV->PV, AC->RC, AV->RV continuam ativas
(`_filter_ec_ev_to_progression`). Isso significa:

- Se um cluster era EC mas foi promovido a PC, a lista `exc_aus` nao tem
  mais o EC - so tem o PC em `progressions`
- Condicoes `EC ou PC` funcionam porque checam ambas as listas
- Condicoes `EC ou EV` **NAO** casariam num cluster promovido a PC (porque
  ele foi removido de exc_aus) - usar `EC ou PC` ou quad `AC ou RC ou EC ou PC`

## Arquivos relacionados

- `Oraculo.py` -> `_EXTRA_COND_TYPES`
- `Oraculo.py` -> `_eval_condition` (blocos dos combinados)
- `Oraculo.py` -> `_patched_update_cond_min_pct`
- `Oraculo.py` -> `_patched_rebuild_conditions_ui`
- `cluster_strategy.py` -> nao editado (monkey-patch preserva a integridade)
