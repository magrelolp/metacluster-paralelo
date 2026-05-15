# Agente: Velocidade Segura e Protecao de Retrace

> Arquivo: Oraculo.py -> _update_market_metrics (calculo)
> Arquivo: Oraculo.py -> speed protect (pausa automatica)

## Visao geral

Sistema que calcula em tempo real se a velocidade do mercado permite
que a estrategia de retracao no forming cluster funcione corretamente.
Se a velocidade for insegura por mais de N segundos, pausa automaticamente
o modo real. Despausa automaticamente apos N segundos seguro.

## Formula

```
corpo_estimado = (delta / (step / tick_size)) * step
velocidade_maxima_segura = corpo_estimado / (4 * POLL_SEC)
margem = velocidade_maxima_segura / velocidade_mercado_atual
```

Onde:
- corpo_estimado: altura em preco do corpo medio do cluster
- 4 = 2 (ida+volta retrace) * 2 (garantir 2 polls na janela)
- velocidade_mercado: calculada dos ultimos 3s de ticks (preco/segundo)

## Auto-ajuste integrado

Quando o Auto S/D muda step/delta, o calculo se adapta automaticamente:
1. `_maybe_auto_adjust` muda `engine.price_step` e `CLUSTER_CRITERION`
2. No proximo ciclo (100ms), `_update_market_metrics` recalcula
3. Se novo step for muito pequeno → margem cai → pode pausar
4. Se Auto S/D voltar a subir step → margem sobe → despausa

Ciclo de protecao:
```
Auto S/D reduz step → margem cai → PAUSA modo real
→ Auto S/D ajusta de volta → margem sobe → DESPAUSA
```

## Escala de cores

| Margem | Cor | Hex | Significado |
|--------|-----|-----|-------------|
| >= 3.0x | Verde | #44ff44 | Muito seguro |
| >= 1.5x | Amarelo | #ffcc44 | Seguro |
| >= 1.0x | Laranja | #ff8800 | Limite |
| < 1.0x | Vermelho | #ff4444 | Inseguro - PAUSA |

## Delay de pausa/despausa

Para evitar oscilacao rapida (liga/desliga), usa delays:

- **Delay pausa** (default 3s): velocidade insegura por 3 segundos → PAUSA
- **Delay despausa** (default 5s): velocidade segura por 5 segundos → DESPAUSA

Variaveis:
- `_speed_pause_delay`: segundos inseguro antes de pausar
- `_speed_unpause_delay`: segundos seguro antes de despausar
- `_speed_unsafe_since`: timestamp de quando ficou inseguro
- `_speed_safe_since`: timestamp de quando ficou seguro

Configuravel no Menu Desenvolvedor (secao 6).

## Metricas em tempo real

Calculadas a cada ciclo de _update_ui (~100ms):

### Velocidade de preco (preco/segundo)
- Coleta bid a cada ciclo em buffer de 3 segundos (`_prev_bids_for_speed`)
- Soma dos |diff| entre bids consecutivos / tempo total
- Variavel: `_market_price_speed`

### Margem de seguranca
- `_retrace_safety_margin = max_safe / market_price_speed`
- Mostrada no toolbar: `Ret:2.4x` (com cor)
- Mostrada na barra inferior: `Max:3.75/s Atual:3.17/s Folga:1.2x`

### Velocidade maxima segura
- `_retrace_max_safe_speed = corpo_estimado / (4 * poll_sec)`
- Recalculada a cada ciclo (adapta a mudancas de step/delta/poll)

## Visual quando PAUSADO

### Toast grande no canvas
- Fonte 18 bold laranja (#ff8800)
- Texto: "VELOCIDADE INSEGURA - REAL PAUSADO"
- Subtexto: "Max:3.75/s | Atual:5.20/s | Folga:0.7x"
- Permanece visivel enquanto pausado (redesenhado a cada _draw)

### Indicador pulsante (canto direito)
- Normal: pisca vermelho/escuro a cada 800ms
- PAUSADO: para de piscar, fica laranja fixo com "| PAUSADO"
- Volta a piscar quando despausa

### Barra inferior
- Normal: verde com info de velocidade
- PAUSADO: laranja com "VELOCIDADE INSEGURA - REAL PAUSADO"

## 3 Checks de protecao (qualquer um pausa)

1. **Clusters rapidos**: vel normalizada < threshold (default 8s)
2. **Spread alto**: spread/step > threshold (default 1.5)
3. **Retrace inseguro**: margem < 1.0x (velocidade de preco)

## Menu Desenvolvedor

### Secao 5: AUTO-AJUSTE STEP/DELTA
- Alvo (seg), Thr.Vel (seg), Thr.S/P, Pos.Reais (seg)

### Secao 6: DELAY PROTECAO VELOCIDADE
- Pausa (seg): default 3 — tempo inseguro antes de pausar
- Despausa (seg): default 5 — tempo seguro antes de despausar
- Botoes APLICAR / DEFAULT
- Persistido em visual_settings.json

## Referencia: XAUUSDm velocidade tipica

| Momento | Ticks/s | Preco/s |
|---------|---------|---------|
| Domingo noite | ~27 | ~3.2 |
| Asia calma | ~15 | ~1.5 |
| Londres abertura | ~50 | ~6.0 |
| Noticias (NFP) | ~100+ | ~15+ |

## Tabela seguranca XAUUSDm (poll 100ms)

| Step | Delta | Corpo | Vel.Max Segura | Folga tipica |
|------|-------|-------|----------------|-------------|
| 0.150 | 1500 | 1.500 | 3.750/s | 1.2x |
| 0.100 | 1000 | 1.000 | 2.500/s | 0.8x RISCO |
| 0.035 | 500 | 0.500 | 1.250/s | 0.4x RISCO |
| 0.300 | 3000 | 3.000 | 7.500/s | 2.4x |

## Variaveis de estado

- `_market_price_speed`: float, preco/segundo atual
- `_retrace_max_safe_speed`: float, vel maxima segura calculada
- `_retrace_safety_margin`: float, margem (max_safe / atual)
- `_prev_bids_for_speed`: list[(time, bid)], buffer 3s
- `_speed_protect_paused`: bool, True quando pausado
- `_speed_unsafe_since`: float, timestamp inicio inseguro
- `_speed_safe_since`: float, timestamp inicio seguro
- `_speed_pause_delay`: float, segundos de delay para pausar (default 3)
- `_speed_unpause_delay`: float, segundos de delay para despausar (default 5)

## Arquivos relacionados

- Oraculo.py -> _update_market_metrics (calculo a cada ciclo)
- Oraculo.py -> _pulse_indicator (para de piscar quando pausado)
- Oraculo.py -> _check_strategies_on_close (checa _speed_protect_paused)
- Oraculo.py -> _check_forming_conditions (checa _speed_protect_paused)
- Oraculo.py -> _send_order_threaded (nao chamado se pausado)
- Oraculo.py -> Menu Desenvolvedor secao 6 (delay configuravel)
- VELOCIDADE SEGURA RETRACAO.md (documentacao com formulas)
