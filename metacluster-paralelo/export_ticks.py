"""Exporta ticks do MT5 no mesmo formato do XAUUSDm.csv.
Uso: python export_ticks.py [--symbol XAUUSDm] [--days 30] [--out XAUUSDm_30d.csv]
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

import MetaTrader5 as mt5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="XAUUSDm")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if not mt5.initialize():
        print(f"[ERRO] mt5.initialize falhou: {mt5.last_error()}")
        sys.exit(1)

    if not mt5.symbol_select(args.symbol, True):
        print(f"[ERRO] nao foi possivel selecionar {args.symbol}")
        mt5.shutdown()
        sys.exit(1)

    to_dt = datetime.now(timezone.utc)
    from_dt = to_dt - timedelta(days=args.days)
    print(f"[1/3] Buscando ticks {args.symbol} "
          f"de {from_dt:%Y-%m-%d %H:%M} ate {to_dt:%Y-%m-%d %H:%M} "
          f"({args.days} dias)")

    ticks = mt5.copy_ticks_range(args.symbol, from_dt, to_dt, mt5.COPY_TICKS_ALL)
    if ticks is None or len(ticks) == 0:
        print(f"[ERRO] Nenhum tick retornado: {mt5.last_error()}")
        mt5.shutdown()
        sys.exit(1)
    print(f"      {len(ticks):,} ticks recebidos")

    here = os.path.dirname(os.path.abspath(__file__))
    out = args.out or f"{args.symbol}_{args.days}d.csv"
    out_path = out if os.path.isabs(out) else os.path.join(here, out)

    print(f"[2/3] Gravando: {out_path}")
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        f.write("<DATE>\t<TIME>\t<BID>\t<ASK>\t<LAST>\t<VOLUME>\t<FLAGS>\n")
        for t in ticks:
            time_msc = int(t["time_msc"])
            sec = time_msc // 1000
            ms = time_msc % 1000
            dt = datetime.fromtimestamp(sec, tz=timezone.utc)
            date_s = dt.strftime("%Y.%m.%d")
            time_s = dt.strftime("%H:%M:%S") + f".{ms:03d}"
            bid = t["bid"]
            ask = t["ask"]
            last = t["last"]
            vol = int(t["volume"])
            flags = int(t["flags"])
            last_s = f"{last:.3f}" if last else ""
            vol_s = str(vol) if vol else ""
            f.write(f"{date_s}\t{time_s}\t{bid:.3f}\t{ask:.3f}\t"
                    f"{last_s}\t{vol_s}\t{flags}\n")

    print(f"[3/3] Pronto. Arquivo: {out_path}")
    mt5.shutdown()


if __name__ == "__main__":
    main()
