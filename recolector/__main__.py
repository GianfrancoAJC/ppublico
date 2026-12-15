"""Recolector diario de precios.

Uso:
  python -m recolector --tienda wong --salida out
  python -m recolector --tienda tottus --salida out --mapa-ean out/tottus_ean.parquet
  python -m recolector --tienda metro --salida out --prueba   # corrida corta
  python -m recolector --tienda ripley --salida out           # falabella, ripley, tambo: igual

Por diseño, en pantalla solo se imprimen conteos y estados, nunca precios ni productos:
los logs de GitHub Actions del repositorio público son visibles para cualquiera.
"""
import argparse
import sys
import time
from pathlib import Path

from . import falabella, ripley, tambo, tottus, vtex
from .comun import escribir_parquet, fecha_lima

VTEX = {  # tienda: (host, solo lo que vende la propia tienda)
    "metro": ("www.metro.pe", False),
    "wong": ("www.wong.pe", False),
    "plazavea": ("www.plazavea.com.pe", True),  # sin marketplace
    "oechsle": ("www.oechsle.pe", True),        # sin marketplace
    "makro": ("www.makro.plazavea.com.pe", False),  # mayorista (InRetail)
    "coolbox": ("www.coolbox.pe", False),       # tecnología; marketplace pequeño, se guarda todo
}
OTRAS = {"falabella": falabella, "ripley": ripley, "tambo": tambo}  # recolectar(max_categorias, log)
TIENDAS = list(VTEX) + ["tottus"] + list(OTRAS)
MINIMOS = {"metro": 15000, "wong": 20000, "plazavea": 5000, "oechsle": 2000, "tottus": 10000,
           "makro": 6000, "coolbox": 6000, "falabella": 1200, "ripley": 1000, "tambo": 700}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tienda", required=True, choices=TIENDAS)
    ap.add_argument("--salida", default="out")
    ap.add_argument("--mapa-ean", help="mapa sku->EAN de Tottus (se lee y se actualiza)")
    ap.add_argument("--max-ean", type=int, default=3000)
    ap.add_argument("--prueba", action="store_true", help="corrida corta para probar")
    args = ap.parse_args()

    t0 = time.time()
    Path(args.salida).mkdir(parents=True, exist_ok=True)
    log = lambda m: print(m, flush=True)

    if args.tienda in VTEX:
        host, solo = VTEX[args.tienda]
        filas, _ = vtex.recolectar(args.tienda, host, solo, max_hojas=15 if args.prueba else None, log=log)
    elif args.tienda in OTRAS:
        filas = OTRAS[args.tienda].recolectar(max_categorias=4 if args.prueba else None, log=log)
    else:
        mapa = tottus.leer_mapa(args.mapa_ean) if args.mapa_ean else {}
        filas, mapa = tottus.recolectar(mapa, max_ean=40 if args.prueba else args.max_ean,
                                        max_categorias=3 if args.prueba else None, log=log)
        if args.mapa_ean:
            tottus.guardar_mapa(mapa, args.mapa_ean)

    ruta = Path(args.salida) / f"{fecha_lima()}_{args.tienda}.parquet"
    if not filas:
        # Sin archivo: no se sube nada y el siguiente intento programado del día la reintenta
        # (un archivo vacío la marcaría como ya recolectada).
        log(f"ERROR: {args.tienda} trajo 0 filas; no se guarda archivo. Posible bloqueo o cambio en la web.")
        return 1
    n = escribir_parquet(filas, ruta)
    log(f"{args.tienda}: {n} filas guardadas en {ruta.name} ({ruta.stat().st_size/1e6:.1f} MB) "
        f"en {(time.time()-t0)/60:.1f} min")
    if not args.prueba and n < MINIMOS[args.tienda]:
        log(f"ERROR: {args.tienda} trajo {n} filas, menos del mínimo esperado ({MINIMOS[args.tienda]}). "
            "Posible bloqueo o cambio en la web.")
        return 1  # el archivo igual se sube, pero el job queda en rojo y llega un correo
    return 0


if __name__ == "__main__":
    sys.exit(main())
