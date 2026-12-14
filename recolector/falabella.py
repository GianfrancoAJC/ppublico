"""Falabella.com.pe: tecnología y electrohogar vendidos por la propia Falabella.

Misma plataforma que Tottus (Next.js, datos en __NEXT_DATA__). El catálogo de estas
secciones es casi todo marketplace (~690 mil productos frente a ~1 900 propios), así
que se filtra por vendedor = FALABELLA, igual que en Plaza Vea y Oechsle.
Las fichas no publican EAN en tecnología; el modelo va en el nombre.
"""
import math
from concurrent.futures import ThreadPoolExecutor

from .comun import ahora_utc, fecha_lima, get
from .tottus import _buscar, _fila, _next_data

HOST = "https://www.falabella.com.pe/falabella-pe"
SECCIONES = ("Tecnología", "Electrohogar")
VENDEDOR = "f.derived.variant.sellerId=FALABELLA"
ORDEN = "sortBy=derived.price.search%2Casc"
POR_PAGINA = 48


def _datos(ruta, extra):
    sep = "&" if "?" in ruta else "?"
    r = get(f"{HOST}{ruta}{sep}{extra}")
    return _next_data(r.text) if r is not None else None


def categorias():
    """Hojas y subcategorías de Tecnología y Electrohogar según el menú de la portada.

    Se listan primero las hojas (categoría más fina) y al final la subcategoría
    completa, para no perder productos que no cuelgan de ninguna hoja del menú.
    """
    r = get(HOST)
    d = _next_data(r.text) if r is not None else None
    if d is None:
        raise RuntimeError("no se pudo leer la portada de Falabella")
    hojas, subs, vistos = [], [], set()

    def recorrer(o):
        if isinstance(o, dict):
            if o.get("label") in SECCIONES and o.get("subCategories") and o["label"] not in vistos:
                vistos.add(o["label"])
                for s in o["subCategories"]:
                    subs.append((f"/{o['label']}/{s['label']}/", s["link"]))
                    for h in s.get("leafCategories") or []:
                        if h.get("label") != "Ver todo":
                            hojas.append((f"/{o['label']}/{s['label']}/{h['label']}/", h["link"]))
            for v in o.values():
                recorrer(v)
        elif isinstance(o, list):
            for v in o:
                recorrer(v)

    recorrer(d)
    if not subs:
        raise RuntimeError("no se encontró el menú de Tecnología/Electrohogar")
    return hojas + subs


def _resolver(link):
    """Algunos enlaces del menú redirigen a otra categoría; con filtros la redirección
    se pierde y cae en la portada. Se resuelve primero sin filtros."""
    r = get(HOST + link)
    if r is None or "/category/" not in r.url:
        return None  # páginas de aterrizaje sin listado (p. ej. "PC Gaming")
    return "/category/" + r.url.split("/category/", 1)[1].split("?", 1)[0]


def _categoria(cat, link, fecha, ts):
    """Recorre la categoría en orden ascendente y descendente de precio (como Tottus)."""
    filas, fallidas, total = {}, 0, 0
    ruta = _resolver(link)
    if ruta is None:
        return cat, 0, filas, 0
    for orden in (ORDEN, ORDEN.replace("asc", "desc")):
        d1 = _datos(ruta, f"{VENDEDOR}&{orden}")
        pag = (_buscar(d1, "pagination") or {}) if d1 else {}
        if not pag:  # sin productos propios en esta categoría
            continue
        total = max(total, int(pag.get("count") or 0))
        for n in range(1, math.ceil(total / POR_PAGINA) + 1):
            d = d1 if n == 1 else _datos(ruta, f"{VENDEDOR}&{orden}&page={n}")
            res = _buscar(d, "results") if d else None
            if not res:
                fallidas += 1
                continue
            for r in res:
                if r.get("isSponsored") or r.get("sellerId") != "FALABELLA_PERU":
                    continue  # anuncios de terceros que se cuelan en el listado
                f = _fila(r, cat, fecha, ts)
                f["tienda"], f["categoria"] = "falabella", cat
                filas.setdefault(f["sku_id"], f)
    return cat, total, filas, fallidas


def recolectar(max_categorias=None, hilos=4, log=print):
    fecha, ts = fecha_lima(), ahora_utc().replace(microsecond=0)
    cats = categorias()[:max_categorias]
    log(f"falabella: {len(cats)} categorías (hojas y subcategorías del menú)")
    filas = {}
    with ThreadPoolExecutor(hilos) as ex:
        for cat, total, f, fallidas in ex.map(lambda c: _categoria(*c, fecha, ts), cats):
            if fallidas:
                log(f"falabella: {cat}: {len(f)}/{total} ({fallidas} páginas fallidas)")
            for k, v in f.items():
                filas.setdefault(k, v)  # se queda con la categoría más fina (las hojas van primero)
    log(f"falabella: {len(filas)} SKUs propios")
    return list(filas.values())
