"""Ripley (simple.ripley.com.pe): tecnología y electrohogar vendidos por la propia Ripley.

Next.js; los productos del listado vienen en __NEXT_DATA__ ->
props.pageProps.findabilityProps.data (products, total, aggregations).
Como en Falabella, la mayor parte de estas secciones es marketplace, así que se
filtra por "Vendido por: Ripley". El listado no publica EAN ni precio con tarjeta.
"""
import math
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from .comun import ahora_utc, fecha_lima, get, js
from .tottus import _next_data

BASE = "https://simple.ripley.com.pe"
SECCIONES = (("tecnologia", "Tecnología"), ("electrohogar", "Electrohogar"))
VENDEDOR = "facets=Vendido%20por%3ARipley"
POR_PAGINA = 48
VITRINAS = re.compile(r"marca|promoci|oferta|oculto", re.I)  # no son categorías de producto
PROFUNDIDAD = 2  # sección / categoría (el tercer nivel multiplica las páginas, de ~5 MB cada una)


def _pagina(ruta, extra=""):
    r = get(f"{BASE}{ruta}?{VENDEDOR}{extra}")
    d = _next_data(r.text) if r is not None else None
    try:
        return d["props"]["pageProps"]
    except (TypeError, KeyError):
        return None


def _datos(pp):
    """Bloque de productos de la página ({} si no viene, p. ej. vitrinas sin listado)."""
    return ((pp or {}).get("findabilityProps") or {}).get("data") or {}


def _etiquetas_agregadas(aggs):
    """Nombres de todas las categorías del árbol de agregaciones (las reales)."""
    out = set()

    def recorrer(vals):
        for v in vals or []:
            out.add(v.get("label"))
            recorrer(v.get("values"))

    recorrer((aggs or {}).get("categories"))
    return out


def _arbol(ruta, nombre, nivel=1):
    """Lista (ruta_url, ruta_nombres) de las categorías reales, de la más fina a la más gruesa.

    El menú mezcla categorías con vitrinas de marca y promociones ("Marca HP",
    "Ofertas"...); solo se siguen los hijos que aparecen en el árbol de categorías
    de las agregaciones, que es el de los productos.
    """
    pp = _pagina(ruta)
    if pp is None:
        return []
    out = []
    if nivel < PROFUNDIDAD:
        reales = _etiquetas_agregadas(_datos(pp).get("aggregations"))
        for h in pp.get("catalog", {}).get("categories") or []:
            if h.get("name") in reales and h.get("url") and not VITRINAS.search(h["name"]):
                out += _arbol(h["url"], f"{nombre}{h['name']}/", nivel + 1)
    return out + [(ruta, nombre)]


def _slug(texto):
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def _fila(p, cat, fecha, ts):
    precio = p.get("priceNumber")
    lista = p.get("masterPriceNumber") or precio
    etiquetas = [b.get("label") or b.get("value")
                 for k in ("badgesTop", "badgesMiddle", "badgesBottom") for b in p.get(k) or []
                 if isinstance(b, dict)]
    ppid = str(p.get("parentProductID") or "")
    return {
        "fecha": fecha, "ts_utc": ts, "tienda": "ripley",
        "product_id": ppid, "sku_id": str(p.get("sku")), "ean": None,
        "nombre": (p.get("name") or "").strip(), "marca": p.get("brand"), "categoria": cat,
        "vendedor": p.get("seller"),
        "precio_lista": float(lista) if lista is not None else None,
        "precio": float(precio) if precio is not None else None, "precio_tarjeta": None,
        "stock": None, "disponible": p.get("inStock"),
        "promos": js({"descuento": p.get("discount"), "puntos": p.get("ripleyPoints")}
                     if p.get("discount") or p.get("ripleyPoints") else None),
        "etiquetas": js(etiquetas),
        "url": f"{BASE}/{_slug(p.get('name'))}-{ppid.lower()}" if ppid else None,
    }


def _categoria(ruta, cat, fecha, ts):
    """Recorre la categoría en orden ascendente y descendente de precio."""
    filas, fallidas, total = {}, 0, 0
    for orden in ("price_asc", "price_desc"):
        p1 = _pagina(ruta, f"&orderBy={orden}")
        if not _datos(p1):
            fallidas += 1
            continue
        total = max(total, int(_datos(p1).get("total") or 0))
        for n in range(1, math.ceil(total / POR_PAGINA) + 1):
            pp = p1 if n == 1 else _pagina(ruta, f"&orderBy={orden}&page={n}")
            prods = _datos(pp).get("products")
            if not prods:
                fallidas += 1
                continue
            for p in prods:
                if p.get("seller") != "RIPLEY":
                    continue  # anuncios patrocinados de marketplace que se cuelan
                f = _fila(p, cat, fecha, ts)
                filas.setdefault(f["sku_id"], f)
    return cat, total, filas, fallidas


def recolectar(max_categorias=None, hilos=4, log=print):
    fecha, ts = fecha_lima(), ahora_utc().replace(microsecond=0)
    cats = []
    for slug, nombre in SECCIONES:
        arbol = _arbol(f"/{slug}", f"/{nombre}/")
        if not arbol:
            raise RuntimeError(f"no se pudo leer la sección {nombre} de Ripley")
        cats += arbol
    cats = cats[:max_categorias] if max_categorias else cats
    log(f"ripley: {len(cats)} categorías")
    filas = {}
    with ThreadPoolExecutor(hilos) as ex:
        for cat, total, f, fallidas in ex.map(lambda c: _categoria(*c, fecha, ts), cats):
            if fallidas:
                log(f"ripley: {cat}: {len(f)}/{total} ({fallidas} páginas fallidas)")
            for k, v in f.items():
                filas.setdefault(k, v)  # gana la categoría más fina (van primero)
    log(f"ripley: {len(filas)} SKUs propios")
    return list(filas.values())
