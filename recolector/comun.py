"""Utilidades compartidas: sesión HTTP con reintentos, fechas y escritura Parquet."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

try:  # En Windows, usa el almacén de certificados del sistema (en Linux no hace falta)
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

import pyarrow as pa
import pyarrow.parquet as pq
import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
LIMA = timezone(timedelta(hours=-5))  # Perú no usa horario de verano

_local = threading.local()


def ahora_utc():
    return datetime.now(timezone.utc)


def fecha_lima():
    return datetime.now(LIMA).date().isoformat()


def _sesion():
    if not hasattr(_local, "s"):
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "Accept-Language": "es-PE,es;q=0.9"})
        _local.s = s
    return _local.s


def get(url, reintentos=4, timeout=60):
    """GET con reintentos. Devuelve la respuesta (200/206) o None."""
    for i in range(reintentos):
        try:
            r = _sesion().get(url, timeout=timeout)
            if r.status_code in (200, 206):
                return r
            if r.status_code in (400, 403, 404):
                return None
        except requests.RequestException:
            pass
        time.sleep(4 * (i + 1))
    return None


def a_float(x):
    if x is None or x == "":
        return None
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def js(obj):
    """JSON compacto (o None si está vacío)."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if obj else None


ESQUEMA = pa.schema([
    ("fecha", pa.string()),          # fecha de Lima (YYYY-MM-DD)
    ("ts_utc", pa.timestamp("s", tz="UTC")),
    ("tienda", pa.string()),
    ("product_id", pa.string()),
    ("sku_id", pa.string()),
    ("ean", pa.string()),
    ("nombre", pa.string()),
    ("marca", pa.string()),
    ("categoria", pa.string()),      # ruta completa de la categoría
    ("vendedor", pa.string()),
    ("precio_lista", pa.float64()),  # precio "antes" / tachado
    ("precio", pa.float64()),        # precio de venta online
    ("precio_tarjeta", pa.float64()),  # precio con tarjeta de la tienda (si se publica como precio)
    ("stock", pa.int64()),
    ("disponible", pa.bool_()),
    ("promos", pa.string()),         # JSON: promociones / precios con tarjeta
    ("etiquetas", pa.string()),      # JSON: etiquetas de campaña (Black Friday, Navidad...)
    ("url", pa.string()),
])


def escribir_parquet(filas, ruta):
    tabla = pa.Table.from_pylist(filas, schema=ESQUEMA)
    pq.write_table(tabla, ruta, compression="zstd", compression_level=9)
    return tabla.num_rows
