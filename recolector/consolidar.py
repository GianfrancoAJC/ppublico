"""Consolidación semanal en el repositorio privado.

Junta los archivos diarios (release "diario") de cada semana ISO ya cerrada en un
solo Parquet por tienda (release "datos-AAAA"), ordenado por producto y fecha para
que comprima mejor. Solo borra los diarios después de comprobar que el archivo
semanal subido tiene todas las filas.

Requiere las variables de entorno DATA_REPO (usuario/repo privado) y GH_TOKEN.
"""
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .comun import fecha_lima

REPO = os.environ["DATA_REPO"]
DIARIO = "diario"
PATRON = re.compile(r"^(\d{4}-\d{2}-\d{2})_([a-z]+)\.parquet$")


def gh(*args, check=True):
    r = subprocess.run(["gh", *args, "-R", REPO], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1]} falló: {r.stderr.strip()[:300]}")
    return r


def asegurar_release(tag):
    if gh("release", "view", tag, check=False).returncode != 0:
        gh("release", "create", tag, "--title", tag, "--notes", "Datos consolidados por semana ISO.",
           check=False)
        gh("release", "view", tag)  # falla si de verdad no existe


def assets(tag):
    r = gh("release", "view", tag, "--json", "assets", "-q", ".assets[].name", check=False)
    return r.stdout.split() if r.returncode == 0 else []


def main():
    hoy = date.fromisoformat(fecha_lima())
    semana_actual = hoy.isocalendar()[:2]
    grupos = defaultdict(list)
    for nombre in assets(DIARIO):
        m = PATRON.match(nombre)
        if not m:
            continue
        d = date.fromisoformat(m.group(1))
        anio, sem, _ = d.isocalendar()
        if (anio, sem) < semana_actual:  # solo semanas cerradas
            grupos[(anio, sem, m.group(2))].append(nombre)

    if not grupos:
        print("Nada que consolidar.")
        return 0

    errores = 0
    for (anio, sem, tienda), nombres in sorted(grupos.items()):
        tag = f"datos-{anio}"
        semanal = f"semana_{anio}-W{sem:02d}_{tienda}.parquet"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for n in nombres:
                gh("release", "download", DIARIO, "-p", n, "-D", str(tmp), "--clobber")
            asegurar_release(tag)
            previo = semanal in assets(tag)
            if previo:  # re-ejecución: incluir lo ya consolidado
                gh("release", "download", tag, "-p", semanal, "-D", str(tmp / "previo"), "--clobber")
            tablas = [pq.read_table(tmp / n) for n in nombres]
            if previo:
                tablas.append(pq.read_table(tmp / "previo" / semanal))
            t = pa.concat_tables(tablas, promote_options="default")
            # sin duplicados (mismo día, SKU y vendedor) por si un día se recolectó dos veces
            clave = pc.binary_join_element_wise(t["fecha"], t["sku_id"], pc.fill_null(t["vendedor"], ""), "|")
            _, idx = np.unique(clave.to_numpy(zero_copy_only=False), return_index=True)
            t = t.take(pa.array(sorted(idx)))
            t = t.sort_by([("sku_id", "ascending"), ("vendedor", "ascending"), ("fecha", "ascending")])
            esperado = t.num_rows
            ruta = tmp / semanal
            pq.write_table(t, ruta, compression="zstd", compression_level=15)
            gh("release", "upload", tag, str(ruta), "--clobber")

            # verificación: volver a bajarlo y contar filas
            gh("release", "download", tag, "-p", semanal, "-D", str(tmp / "check"), "--clobber")
            if pq.read_metadata(tmp / "check" / semanal).num_rows != esperado:
                print(f"ERROR {semanal}: la verificación no coincide; no se borran los diarios")
                errores += 1
                continue
            for n in nombres:
                gh("release", "delete-asset", DIARIO, n, "--yes")
            print(f"{semanal}: {len(nombres)} días, {esperado} filas, "
                  f"{ruta.stat().st_size/1e6:.1f} MB")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
