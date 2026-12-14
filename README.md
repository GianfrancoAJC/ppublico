# Recolector de precios

Recolecta diariamente los precios publicados en las tiendas online de supermercados
y tiendas por departamento del Perú: Metro, Wong, Plaza Vea, Oechsle, Tottus, Makro,
Coolbox, Falabella y Tambo. Ripley tiene recolector, pero no corre en la nube (ver abajo).

Este repositorio contiene solo el código. Los datos no se guardan aquí.

## Cómo funciona

| Workflow | Cuándo | Qué hace |
|---|---|---|
| `diario.yml` | todos los días, intentos a las 05:47, 09:47, 13:47 y 17:47 (Lima) | Recolecta cada tienda en paralelo y sube un Parquet por tienda al almacenamiento de datos. Cada tienda se recolecta una vez por día: el primer intento que GitHub ejecuta la recolecta y los demás la saltan. Revisa también el vencimiento del token. |
| `semanal.yml` | lunes, intentos a las 07:47, 11:47, 15:47 y 19:47 (Lima) | Junta los archivos diarios de la semana anterior en uno por tienda (repetirlo no hace daño). |

Ambos pueden lanzarse a mano desde la pestaña **Actions → Run workflow**.

### Secretos necesarios (Settings → Secrets and variables → Actions)

- `DATA_REPO`: repositorio donde se guardan los datos (`usuario/repo`).
- `DATA_REPO_TOKEN`: token *fine-grained* con permiso **Contents: Read and write** solo sobre ese repositorio.

## Uso local

```bash
pip install -r requirements.txt
python -m recolector --tienda wong --salida out            # corrida completa
python -m recolector --tienda metro --salida out --prueba  # corrida corta
```

En pantalla solo se imprimen conteos y estados, nunca precios ni productos.

## Columnas

`fecha` (Lima), `ts_utc`, `tienda`, `product_id`, `sku_id`, `ean`, `nombre`, `marca`,
`categoria`, `vendedor`, `precio_lista` (precio "antes"), `precio` (precio online),
`precio_tarjeta` (Tottus: CMR), `stock`, `disponible`, `promos` (JSON con promociones y
precios con tarjeta), `etiquetas` (JSON con campañas: Black Friday, Navidad…), `url`.

Notas por tienda:
- **Plaza Vea y Oechsle**: solo productos vendidos por la propia tienda (sin marketplace) y con stock.
- **Makro y Coolbox** (VTEX): catálogo completo, con y sin stock. En Coolbox ~2/3 de las filas
  son de vendedores del marketplace (columna `vendedor`).
- **Falabella y Ripley**: solo Tecnología y Electrohogar vendidos por la propia tienda (el resto de
  esas secciones es marketplace: cientos de miles de productos). Sin EAN ni stock; el modelo va
  en el nombre. Falabella trae precio CMR en `precio_tarjeta`; Ripley no publica el de su tarjeta
  en el listado.
- **Ripley: fuera de la corrida diaria.** Su protección anti-bots (Cloudflare) bloquea las IPs de
  GitHub Actions. El recolector (`--tienda ripley`) funciona desde una conexión normal; no se
  intenta evadir el bloqueo.
- **Tambo**: precio del canal delivery con el menú por defecto (sin dirección). Sin EAN, marca ni
  stock. `etiquetas` guarda todas las vitrinas del producto (p. ej. "Navidad").
- **Tottus**: el EAN y la ruta de categoría (`/Desayunos/Leches/Leches Evaporadas/`) se obtienen
  de la ficha de cada producto una sola vez y se guardan en un mapa; los productos nuevos se
  completan de a 3000 por día. Mientras un producto no tenga ficha leída, `categoria` queda como
  `Categoría principal|código interno`.
