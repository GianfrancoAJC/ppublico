"""Tambo (tambo.pe/pedir, plataforma Justo / Remix).

Cada página trae sus datos en window.__remixContext. El árbol de categorías viene en
root.website.categoryTree y los productos de cada categoría en
categoryInSpanishWithSlug.categoryData.products, con basePrice (precio "antes") y
finalPrice. Es el precio del canal de delivery con el menú por defecto (sin elegir
dirección), que puede diferir del de la tienda física. No hay EAN ni marca.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .comun import a_float, ahora_utc, fecha_lima, get, js

BASE = "https://www.tambo.pe"
# Vitrinas temáticas: un producto suyo también está en su categoría real. Se recorren
# al final y su nombre se guarda en "etiquetas" (sirve para estudiar campañas).
TEMATICAS = ("Navidad", "Promociones Kikiriki", "Marcas Tambo", "Originales de Tambo")


def _contexto(url):
    r = get(url)
    if r is None:
        return None
    m = re.search(r"window\.__remixContext = (\{.*?\});</script>", r.text, re.S)
    try:
        return json.loads(m.group(1))["state"]["loaderData"] if m else None
    except (ValueError, KeyError):
        return None


def categorias(intentos=4, pausa=30):
    """(id, ruta) de todas las categorías: hojas antes que padres, temáticas al final.

    El 15-12-2026 la web respondió una vez con el árbol vacío (falla pasajera de su lado):
    se reintenta con pausas crecientes antes de rendirse."""
    arbol = None
    for i in range(intentos):
        ld = _contexto(f"{BASE}/pedir")
        try:
            arbol = ld["root"]["website"]["categoryTree"]
        except (TypeError, KeyError):
            arbol = None
        if arbol:
            break
        if i < intentos - 1:
            time.sleep(pausa * (i + 1))
    if not arbol:
        raise RuntimeError("Tambo devolvió el árbol de categorías vacío o ilegible")
    out = []

    def recorrer(nodos, ruta):
        for n in nodos:
            r = ruta + [n["name"]]
            recorrer(n.get("subCategories") or [], r)
            out.append((n["_id"], "/" + "/".join(r) + "/"))  # padre después de sus hijas

    recorrer(arbol, [])
    return sorted(out, key=lambda c: c[1].split("/")[1] in TEMATICAS)  # orden estable


def _productos(cat_id):
    ld = _contexto(f"{BASE}/pedir/categoria/c/{cat_id}")  # el slug no importa, sí el id
    try:
        p = ld["categoryInSpanishWithSlug"]["categoryData"]["products"]
    except (TypeError, KeyError):
        return None
    return list(p.values()) if isinstance(p, dict) else p


def _fila(p, cat, fecha, ts):
    a = p.get("availabilityAt") or {}
    precio = a_float(a.get("finalPrice"))
    return {
        "fecha": fecha, "ts_utc": ts, "tienda": "tambo",
        "product_id": p["_id"], "sku_id": p["_id"], "ean": None,
        "nombre": (p.get("name") or "").strip(), "marca": None, "categoria": cat,
        "vendedor": "Tambo",
        "precio_lista": a_float(a.get("basePrice")) or precio, "precio": precio,
        "precio_tarjeta": None, "stock": None, "disponible": a.get("available"),
        "promos": js({"menu": a.get("menuId"), "sellos": p.get("informativeStamps") or None,
                      "max_compra": p.get("maxPurchaseQuantity")}),
        "etiquetas": js(sorted({c.get("name") for c in p.get("categories") or [] if c.get("name")})),
        "url": BASE + p["path"] if p.get("path") else None,
    }


def recolectar(max_categorias=None, hilos=4, log=print):
    fecha, ts = fecha_lima(), ahora_utc().replace(microsecond=0)
    cats = categorias()[:max_categorias]
    log(f"tambo: {len(cats)} categorías")
    filas, fallidas = {}, 0
    with ThreadPoolExecutor(hilos) as ex:
        for (cid, ruta), prods in zip(cats, ex.map(lambda c: _productos(c[0]), cats)):
            if prods is None:
                fallidas += 1
                continue
            for p in prods:
                filas.setdefault(p["_id"], _fila(p, ruta, fecha, ts))  # gana la categoría más fina
    log(f"tambo: {len(filas)} productos" + (f" ({fallidas} categorías fallidas)" if fallidas else ""))
    return list(filas.values())
