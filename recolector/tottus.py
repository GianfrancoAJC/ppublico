"""Tottus (plataforma de Falabella): precios desde los listados por categoría.

El listado no trae el EAN; este sale de la ficha de cada producto. Como el EAN no
cambia, se consulta una sola vez por producto y se guarda en un mapa (sku -> ean)
que vive junto a los datos, en el repositorio privado.
"""
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, unquote_plus

import pyarrow as pa
import pyarrow.parquet as pq

from .comun import a_float, ahora_utc, fecha_lima, get, js

BASE = "https://www.tottus.com.pe/tottus-pe/lista"
RAIZ = ("CATG16049", "Tottus")
ORDEN = "sortBy=derived.currentPrice%2Casc"  # orden estable (el de "recomendados" cambia)
POR_PAGINA = 48
SIN_EAN_PRIMERO = ("Vestuario",)  # categorías que se enriquecen con EAN al final


def _next_data(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def _buscar(o, clave):
    if isinstance(o, dict):
        if clave in o:
            return o[clave]
        for v in o.values():
            r = _buscar(v, clave)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = _buscar(v, clave)
            if r is not None:
                return r
    return None


def _pagina(cat_id, nombre, n, orden=ORDEN):
    r = get(f"{BASE}/{cat_id}/{quote(nombre)}?{orden}&page={n}")
    if r is None:
        return None
    d = _next_data(r.text)
    return d


def categorias():
    d = _pagina(*RAIZ, 1)
    if d is None:
        raise RuntimeError("no se pudo leer la página raíz de Tottus")
    for f in _buscar(d, "facets") or []:
        if "L1_category_paths" in json.dumps(f)[:2000]:
            out = []
            for v in f["values"]:
                m = re.findall(r"(CATG\d+)%7C%7C((?:(?!%2F|&).)+)", v["url"])
                if len(m) >= 2:
                    out.append((m[-1][0], unquote_plus(m[-1][1]), int(v["count"])))
            return out
    raise RuntimeError("no se encontró el filtro de categorías")


def _precios(lista):
    out = {}
    for p in lista or []:
        v = p.get("price")
        v = v[0] if isinstance(v, list) and v else v
        val = a_float(v)
        if val is not None:
            out.setdefault(p.get("type"), val)
    return out


def _fila(r, cat, fecha, ts):
    pr = _precios(r.get("prices"))
    normal = pr.get("normalPrice")
    venta = pr.get("internetPrice") or pr.get("eventPrice") or normal
    tarjeta = next((v for k, v in pr.items() if k and "cmr" in k.lower()), None)
    etiquetas = [b.get("label") for b in (r.get("badges") or []) + (r.get("multipurposeBadges") or [])
                 if isinstance(b, dict) and b.get("label")]
    promos = {"precios": pr, "badge": (r.get("discountBadge") or {}).get("label"),
              "promociones": r.get("promotions") or None}
    return {
        "fecha": fecha, "ts_utc": ts, "tienda": "tottus",
        "product_id": str(r.get("productId")), "sku_id": str(r.get("skuId")), "ean": None,
        "nombre": r.get("displayName"), "marca": r.get("brand"),
        "categoria": f"{cat}|{r.get('merchantCategoryId') or ''}",
        "vendedor": r.get("sellerName") or r.get("sellerId"),
        "precio_lista": normal or venta, "precio": venta, "precio_tarjeta": tarjeta,
        "stock": None, "disponible": None,
        "promos": js(promos), "etiquetas": js(etiquetas), "url": r.get("url"),
    }


def _categoria(cat_id, nombre, _conteo_menu, fecha, ts):
    """Recorre la categoría en orden de precio ascendente y descendente.

    Los productos con el mismo precio cambian de página entre consultas; juntar
    ambos recorridos cubre ~98% del catálogo (uno solo, ~89%). El conteo del menú
    raíz incluye variantes, así que se usa el de la propia categoría.
    """
    filas, fallidas, total = {}, 0, 0
    for orden in (ORDEN, ORDEN.replace("asc", "desc")):
        d1 = _pagina(cat_id, nombre, 1, orden)
        pag = (_buscar(d1, "pagination") or {}) if d1 else {}
        total = max(total, int(pag.get("count") or 0))
        for n in range(1, math.ceil(total / POR_PAGINA) + 1):
            d = d1 if n == 1 else _pagina(cat_id, nombre, n, orden)
            res = _buscar(d, "results") if d else None
            if not res:
                fallidas += 1
                continue
            for r in res:
                f = _fila(r, nombre, fecha, ts)
                filas.setdefault(f["sku_id"], f)
    return nombre, total, filas, fallidas


def _ean_de(url):
    r = get(url)
    if r is None:
        return None
    m = re.search(r'"okayToShopBarcodes":\s*\[([^\]]*)\]', r.text)
    eans = re.findall(r'"(\d{8,14})"', m.group(1)) if m else []
    return eans[0] if eans else ""  # "" = ficha leída pero sin EAN


def leer_mapa(ruta):
    try:
        t = pq.read_table(ruta).to_pylist()
        return {x["sku_id"]: x for x in t}
    except (FileNotFoundError, OSError):
        return {}


def guardar_mapa(mapa, ruta):
    filas = sorted(mapa.values(), key=lambda x: x["sku_id"])
    esquema = pa.schema([("sku_id", pa.string()), ("product_id", pa.string()),
                         ("ean", pa.string()), ("fecha_alta", pa.string())])
    pq.write_table(pa.Table.from_pylist(filas, schema=esquema), ruta, compression="zstd")


def recolectar(mapa_ean=None, max_ean=3000, max_categorias=None, hilos=4, log=print):
    fecha, ts = fecha_lima(), ahora_utc().replace(microsecond=0)
    cats = categorias()
    if max_categorias:
        cats = cats[:max_categorias]
    log(f"tottus: {len(cats)} categorías, {sum(c[2] for c in cats)} productos anunciados")
    filas = {}
    with ThreadPoolExecutor(hilos) as ex:
        for nombre, total, f, fallidas in ex.map(lambda c: _categoria(*c, fecha, ts), cats):
            log(f"tottus: {nombre}: {len(f)}/{total}" + (f" ({fallidas} páginas fallidas)" if fallidas else ""))
            for k, v in f.items():
                filas.setdefault(k, v)

    # --- EAN: completar con el mapa y consultar fichas nuevas -------------------
    mapa = mapa_ean if mapa_ean is not None else {}
    nuevos = [f for k, f in filas.items() if k not in mapa]
    nuevos.sort(key=lambda f: f["categoria"].split("|")[0] in SIN_EAN_PRIMERO)
    nuevos = nuevos[:max_ean]
    if nuevos:
        with ThreadPoolExecutor(hilos) as ex:
            for f, ean in zip(nuevos, ex.map(lambda f: _ean_de(f["url"]), nuevos)):
                if ean is not None:
                    mapa[f["sku_id"]] = {"sku_id": f["sku_id"], "product_id": f["product_id"],
                                         "ean": ean, "fecha_alta": fecha}
    for k, f in filas.items():
        f["ean"] = (mapa.get(k) or {}).get("ean") or None
    pend = sum(1 for k in filas if k not in mapa)
    log(f"tottus: {len(filas)} SKUs | EAN consultados hoy: {len(nuevos)} | "
        f"con EAN: {sum(1 for f in filas.values() if f['ean'])} | pendientes: {pend}")
    return list(filas.values()), mapa
