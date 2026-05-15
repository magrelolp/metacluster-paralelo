# Agente: Transicao Historico -> Real-Time (estado persistente)

> Arquivos: super_terminal.py e Oraculo.py -> final do bloco historico
> Funcao: evitar divergencia de volumes/clusters entre processamento em batch
> (historico) e processamento incremental (real-time).

## REGRA CRITICA

NUNCA resetar os valores de estado persistente do engine CFD na transicao
historico -> tempo real:

- `eng._prev_price_cfd`
- `eng._prev_ask_cfd`
- `eng._prev_bid_cfd`

Esses valores DEVEM manter os valores do ultimo tick historico processado
para que o primeiro tick live compute o diff corretamente.

## Por que o reset e errado

O branch "primeiro tick" no `feed()` em modo CFD verifica:

```python
if self._prev_price_cfd == 0:
    self._prev_price_cfd = price
    self._prev_ask_cfd = ask
    self._prev_bid_cfd = bid
    if self._first_tick:
        self.add_tick(price, 0, ...)
    continue  # PULA sem computar volume
```

Se resetarmos prev para 0.0 na transicao:
1. O primeiro tick live encontra prev == 0
2. Entra no branch, atualiza prev com os valores desse tick
3. Como `_first_tick` ja e False (historico ja processou), NAO chama add_tick
4. Chama `continue` -> pula o tick sem gerar volume
5. O diff entre ultimo tick historico e primeiro tick live e PERDIDO

## Impacto do bug

- Clusters em real-time divergem do YuCluster intermitentemente
- Historico sempre bate (uma unica chamada feed() processa tudo contiguamente)
- Reabrir o programa "corrige" clusters antigos: ticks viram historico na nova
  abertura, processados sem reset, resultado fica identico ao YuCluster
- A variacao depende da magnitude do movimento no tick perdido:
  - Movimento pequeno: diferenca imperceptivel
  - Movimento grande: cluster fechado com volume errado

## Fix correto

```python
# ---------- TEMPO REAL ----------
# NAO resetar _prev_*_cfd: isso causa perda do diff do primeiro tick live
# Mantemos os valores persistentes do ultimo tick historico
eng._frac_remainder = 0.0  # reset apenas o acumulador fracional
```

O `_frac_remainder` pode ser resetado porque e usado so no modo
"Frac Trunc + Reset" (nao no modo padrao faculdade).

## Delta fantasma

O comentario original do codigo mencionava "protecao contra delta fantasma"
em caso de gap temporal entre historico e live. Esse cenario NAO existe na
pratica:

- O primeiro tick live e sempre o proximo tick sequencial apos o ultimo
  historico (MT5 garante ordenacao temporal)
- Se houvesse um gap real (ex: servidor offline), o diff seria o movimento
  real do preco durante o gap, que deve ser contabilizado
- A dedup por `(time_msc, bid, ask, last, flags)` ja previne duplicacao
  de ticks na fronteira

## Verificacao

Para confirmar que o fix esta ativo:

1. Rodar Oraculo.py com mercado aberto
2. Deixar alguns clusters formarem em real-time
3. Comparar com YuCluster - devem ser identicos
4. Fechar programa e reabrir
5. Os clusters (agora historicos) devem ser IDENTICOS aos que foram vistos
   em real-time (nenhuma "correcao magica" ao reabrir)

Se apos o fix os clusters mudarem ao reabrir, significa que o reset voltou
ou ha outro ponto de divergencia real-time vs historico.

## Arquivos afetados

- `super_terminal.py` linha ~955 (bloco "TEMPO REAL" do main())
- `Oraculo.py` linha ~2587 (bloco "Tempo real" do `_run_engine`)
- `mostrar_cluster_terminal.py` linha ~851 (mesma correcao aplicavel se voltar
  a usar esse arquivo)
