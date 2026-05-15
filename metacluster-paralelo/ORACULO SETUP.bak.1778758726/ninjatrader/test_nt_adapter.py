"""Script de teste do NTAdapter.

Conecta no AddOn MetaClusterBridge (que ja deve estar rodando dentro
do NinjaTrader 8) e testa cada metodo da interface TradingAdapter.

Uso:
    cd "ORACULO SETUP"
    python ninjatrader/test_nt_adapter.py [SYMBOL]

Default SYMBOL = "EURUSD". Pode mudar pra qualquer simbolo que voce
tenha aberto no NT8 (futures ES 12-25, NQ 12-25, etc).

Sem argumentos, faz um smoke test completo. Verifica:
1. Conexao TCP
2. Ping (heartbeat)
3. GetTerminalInfo
4. GetAccountInfo
5. GetSymbolInfo
6. GetTick (snapshot)
7. Subscribe + recebe ticks por 10 segundos
8. copy_ticks_from filtrando do buffer
9. Unsubscribe
10. Shutdown limpo
"""
import sys
import time
from datetime import datetime, timedelta, timezone

# Permite rodar do diretorio raiz ORACULO SETUP/
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nt_adapter import NTAdapter


def main():
    symbol = sys.argv[1] if len(sys.argv) > 1 else 'EURUSD'
    print(f"=== Testando NTAdapter (symbol={symbol}) ===\n")

    adapter = NTAdapter()

    # 1. Initialize
    print("[1] initialize()...")
    if not adapter.initialize():
        code, msg = adapter.last_error()
        print(f"    FAIL: ({code}) {msg}")
        print("    Verifica se o MetaClusterBridge AddOn esta rodando "
              "no NinjaTrader 8.")
        return 1
    print(f"    OK — conectado em 127.0.0.1:7777")

    # 2. Terminal info
    print("\n[2] get_terminal_info()...")
    ti = adapter.get_terminal_info()
    if ti is None:
        print("    FAIL — sem resposta")
    else:
        print(f"    connected={ti.connected} trade_allowed={ti.trade_allowed}")
        print(f"    name={ti.name} company={ti.company}")

    # 3. Account info
    print("\n[3] get_account_info()...")
    ai = adapter.get_account_info()
    if ai is None:
        print("    FAIL — sem resposta")
    else:
        print(f"    server={ai.server} currency={ai.currency}")
        print(f"    balance={ai.balance:.2f} equity={ai.equity:.2f} "
              f"profit={ai.profit:+.2f}")

    # 4. Symbol info
    print(f"\n[4] get_symbol_info({symbol!r})...")
    si = adapter.get_symbol_info(symbol)
    if si is None:
        print(f"    FAIL — symbol {symbol!r} desconhecido ou sem dados")
        print("    Verifica se voce tem o simbolo no Market Data no NT.")
    else:
        print(f"    digits={si.digits} point={si.point} "
              f"tick_size={si.tick_size}")
        print(f"    bid={si.bid} ask={si.ask}")

    # 5. Get tick (snapshot)
    print(f"\n[5] get_tick({symbol!r}) [pre-subscribe]...")
    t = adapter.get_tick(symbol)
    if t is None:
        print("    FAIL — sem tick (subscribe primeiro pra ter buffer "
              "ou symbol nao tem cotacao no NT)")
    else:
        print(f"    bid={t.bid} ask={t.ask} last={t.last} "
              f"time_msc={t.time_msc}")

    # 6. Subscribe + recebe stream
    print(f"\n[6] symbol_select({symbol!r}, True) [Subscribe]...")
    if not adapter.symbol_select(symbol, True):
        print("    FAIL — Subscribe rejeitado")
    else:
        # 30s pra dar tempo do BarsRequest historical baixar antes do
        # live ticks comecarem. Pode ser mais lento em primeiro request
        # apos NT iniciar (cache vazio).
        print("    Subscribed — coletando ticks por 30s...")
        t0 = time.time()
        last_print = t0
        count_start = 0
        with adapter._tick_buffers_lock:
            buf = adapter._tick_buffers.get(symbol)
            count_start = len(buf) if buf else 0
        while time.time() - t0 < 30.0:
            time.sleep(0.5)
            with adapter._tick_buffers_lock:
                buf = adapter._tick_buffers.get(symbol)
                cnt = len(buf) if buf else 0
            if time.time() - last_print > 3.0:
                elapsed = int(time.time() - t0)
                print(f"    [{elapsed:>2}s] {cnt} ticks no buffer "
                      f"({cnt - count_start} novos)")
                last_print = time.time()
        with adapter._tick_buffers_lock:
            buf = adapter._tick_buffers.get(symbol)
            final = len(buf) if buf else 0
            if buf and len(buf) > 0:
                lt = buf[-1]
                print(f"    final: {final} ticks, ultimo: "
                      f"bid={lt.bid} ask={lt.ask}")
            else:
                print("    final: 0 ticks (mercado fechado? feed inativo?)")

    # 7. copy_ticks_from
    print(f"\n[7] copy_ticks_from({symbol!r}, agora-5s, 100)...")
    from_dt = datetime.now(timezone.utc) - timedelta(seconds=5)
    ticks = adapter.copy_ticks_from(symbol, from_dt, 100)
    print(f"    {len(ticks)} ticks retornados do buffer (ultimos 5s)")

    # 8. Unsubscribe
    print(f"\n[8] symbol_select({symbol!r}, False) [Unsubscribe]...")
    ok = adapter.symbol_select(symbol, False)
    print(f"    Unsubscribed: {ok}")

    # 9. Shutdown
    print("\n[9] shutdown()...")
    adapter.shutdown()
    print("    OK")
    print("\n=== Teste concluido ===")
    return 0


if __name__ == '__main__':
    sys.exit(main())
