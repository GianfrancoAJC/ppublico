# Recolector de precios

Recolecta diariamente los precios publicados en las tiendas online de supermercados
y tiendas por departamento del Perú (Metro, Wong, Plaza Vea, Oechsle y Tottus).

Este repositorio contiene solo el código. Los datos no se guardan aquí.

## Cómo funciona

| Workflow | Cuándo | Qué hace |
|---|---|---|
| `diario.yml` | todos los días, 06:00 (Lima) | Recolecta cada tienda en paralelo y sube un Parquet por tienda al almacenamiento de datos. Revisa también el vencimiento del token. |
| `semanal.yml` | lunes, 12:00 (Lima) | Junta los archivos diarios de la semana anterior en uno por tienda. |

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
- **Tottus**: el EAN y la ruta de categoría (`/Desayunos/Leches/Leches Evaporadas/`) se obtienen
  de la ficha de cada producto una sola vez y se guardan en un mapa; los productos nuevos se
  completan de a 3000 por día. Mientras un producto no tenga ficha leída, `categoria` queda como
  `Categoría principal|código interno`.
