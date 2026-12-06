"""Tiendas en VTEX (Metro, Wong, Plaza Vea, Oechsle): recorrido por categorías hoja."""
from concurrent.futures import ThreadPoolExecutor

from .comun import a_float, ahora_utc, fecha_lima, get, js

API = "https://{h}/api/catalog_system/pub/products/search?{q}&_from={a}&_to={b}"
POR_PAGINA = 50
TOPE_VTEX = 2500  # VTEX no deja paginar más allá de _from=2500


def hojas(host):
    r = get(f"https://{host}/api/catalog_system/pub/category/tree/3")
    if r is None:
        raise RuntimeError("no se pudo leer el árbol de categorías")

    def recorrer(n, ruta):
        ruta = ruta + [n["id"]]
        if not n.get("children"):
            yield ruta
        for c in n.get("children") or []:
            yield from recorrer(c, ruta)

    return [h for n in r.json() for h in recorrer(n, [])]


def _oferta(item, solo_tienda):
    vendedores = item.get("sellers") or []
    if solo_tienda:
        v = next((s for s in vendedores if str(s.get("sellerId")) == "1"), None)
    else:
        v = next((s for s in vendedores
                  if (s.get("commertialOffer") or {}).get("AvailableQuantity", 0) > 0),
                 vendedores[0] if vendedores else None)
    return v


def _promos(oferta):
    out = []
    for t in oferta.get("PromotionTeasers") or []:
        params = [p for e in [t.get("Effects") or {}] for p in e.get("Parameters") or []]
        out.append({"n": t.get("Name"), "ef": params or None})
    return out


def filas_producto(tienda, base, p, solo_tienda, fecha, ts):
    filas = []
    cat = (p.get("categories") or [None])[0]
    etiquetas = list((p.get("clusterHighlights") or {}).values())
    link = p.get("link") or ""
    if link.startswith("/"):
        link = base + link
    for it in p.get("items") or []:
        v = _oferta(it, solo_tienda)
        if v is None:
            continue
        o = v.get("commertialOffer") or {}
        precio = a_float(o.get("Price"))
        stock = int(o.get("AvailableQuantity") or 0)
        filas.append({
            "fecha": fecha, "ts_utc": ts, "tienda": tienda,
            "product_id": str(p.get("productId")), "sku_id": str(it.get("itemId")),
            "ean": (it.get("ean") or "").strip() or None,
            "nombre": it.get("nameComplete") or p.get("productName"),
            "marca": p.get("brand"), "categoria": cat,
            "vendedor": str(v.get("sellerId")),
            "precio_lista": a_float(o.get("ListPrice")) or precio,
            "precio": precio, "precio_tarjeta": None,
            "stock": stock, "disponible": stock > 0,
            "promos": js(_promos(o)), "etiquetas": js(etiquetas), "url": link,
        })
    return filas


def _total(host, q):
    r = get(API.format(h=host, q=q, a=0, b=0))
    return int((r.headers.get("resources") or "0/0").split("/")[-1]) if r else None


def _rangos(host, q, lo=0.0, hi=1_000_000.0):
    """Parte una consulta por rangos de precio hasta que cada tramo quepa en el tope."""
    total = _total(host, f"{q}&fq=P:[{lo:.2f} TO {hi:.2f}]")
    if total is None or total <= TOPE_VTEX or hi - lo < 0.1:
        return [(lo, hi)]
    medio = round((lo + hi) / 2, 2)
    return _rangos(host, q, lo, medio) + _rangos(host, q, medio, hi)


def _paginar(tienda, host, q, solo_tienda, fecha, ts):
    base, filas, a = f"https://{host}", [], 0
    while a < TOPE_VTEX:
        r = get(API.format(h=host, q=q, a=a, b=a + POR_PAGINA - 1))
        if r is None:
            return filas, "error"
        datos = r.json()
        for p in datos:
            filas += filas_producto(tienda, base, p, solo_tienda, fecha, ts)
        total = int((r.headers.get("resources") or "0/0").split("/")[-1])
        a += POR_PAGINA
        if a >= total or not datos:
            return filas, None
    return filas, "tope2500"


def _hoja(tienda, host, ruta, solo_tienda, fecha, ts):
    q = "fq=C:/" + "/".join(map(str, ruta)) + "/"
    if solo_tienda:
        q += "&fq=sellerId:1"
    filas, err = _paginar(tienda, host, q, solo_tienda, fecha, ts)
    if err != "tope2500":
        return filas, err
    # Categoría con más de 2500 productos: recorrerla por tramos de precio
    # (los bordes se repiten entre tramos; los duplicados se quitan al final).
    filas, peor = [], None
    for lo, hi in _rangos(host, q):
        f, e = _paginar(tienda, host, f"{q}&fq=P:[{lo:.2f} TO {hi:.2f}]", solo_tienda, fecha, ts)
        filas += f
        peor = peor or e
    return filas, peor


def recolectar(tienda, host, solo_tienda=False, max_hojas=None, hilos=4, log=print):
    fecha, ts = fecha_lima(), ahora_utc().replace(microsecond=0)
    lista = hojas(host)
    if max_hojas:
        lista = lista[:max_hojas]
    log(f"{tienda}: {len(lista)} categorías hoja")
    filas, errores, topes = [], 0, 0
    with ThreadPoolExecutor(hilos) as ex:
        for i, (f, err) in enumerate(ex.map(
                lambda r: _hoja(tienda, host, r, solo_tienda, fecha, ts), lista), 1):
            filas += f
            errores += err == "error"
            topes += err == "tope2500"
            if i % 200 == 0:
                log(f"{tienda}: {i}/{len(lista)} hojas, {len(filas)} filas")
    # un producto puede estar en varias categorías: quedarse con una fila por SKU
    unicas = {(x["sku_id"], x["vendedor"]): x for x in filas}
    log(f"{tienda}: {len(unicas)} SKUs | hojas con error: {errores} | hojas en tope: {topes}")
    return list(unicas.values()), {"errores": errores, "topes": topes}
