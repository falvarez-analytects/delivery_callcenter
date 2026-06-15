# Delivery POS Call Center & Logistics (`pos_delivery_callcenter`)

Módulo para Odoo 19 que conecta un flujo de **Call Center** con el **Punto de
Venta (POS)** y añade un sistema de **optimización de rutas de entrega**
(batching automático de pedidos).

---

## 1. Estructura del módulo

```
pos_delivery_callcenter/
├── __init__.py
├── __manifest__.py
├── data/
│   ├── pos_delivery_sequence.xml      # Secuencias PED/ y RUT/
│   └── pos_delivery_cron.xml          # Crons de batching automático
├── models/
│   ├── __init__.py
│   ├── pos_config.py                  # Zona de cobertura, radio, polígono, batching
│   ├── res_partner.py                 # Notas de entrega, POS preferido
│   ├── pos_delivery_order.py          # Pedido de Call Center + líneas + Haversine
│   └── pos_delivery_route.py          # Rutas de despacho + lógica de batching
├── security/
│   ├── ir.model.access.csv
│   └── pos_delivery_security.xml      # Grupos: Agente, Despachador, Administrador
├── static/src/css/
│   └── delivery_callcenter.css
└── views/
    ├── pos_config_views.xml           # Pestaña "Delivery y Logística" en pos.config
    ├── pos_delivery_order_views.xml   # Form Call Center (2 paneles), list, search
    ├── pos_delivery_route_views.xml   # Kanban/List/Form del Despachador
    └── menu_views.xml                 # Menú raíz "Delivery Call Center"
```

---

## 2. Dependencias

- `point_of_sale`
- `base_geolocalize`
- `contacts`
- `mail`
- `hr`

> **Nota:** `base_geolocalize` aporta los campos `partner_latitude` /
> `partner_longitude` en `res.partner` y el botón "Geolocalizar" (usa
> OpenStreetMap/Google según configuración del sistema).

---

## 3. Instalación

1. Copiar la carpeta `pos_delivery_callcenter` a tu directorio de addons.
2. Actualizar la lista de aplicaciones (`Ajustes > Activar modo desarrollador
   > Actualizar lista de aplicaciones`).
3. Instalar el módulo **"Delivery POS Call Center & Logistics"**.

---

## 4. Configuración inicial

### 4.1. Habilitar Delivery en un Punto de Venta

Ir a **Delivery Call Center > Configuración > Configuración de Sucursales**,
abrir el POS deseado y en la pestaña **"Delivery y Logística"**:

| Campo | Descripción |
|---|---|
| `delivery_enabled` | Activa este POS como sucursal de delivery. |
| `branch_latitude` / `branch_longitude` | Coordenadas GPS de la sucursal (origen para Haversine). |
| `delivery_radius` | Radio de cobertura en km (usado si **no** hay polígono). |
| `delivery_zone_polygon` | JSON `[[lon,lat], ...]` con la zona de cobertura. Tiene **prioridad** sobre el radio. |
| `delivery_pricelist_id` | Lista de precios aplicada a pedidos de delivery de este POS. |
| `max_batch_orders` | Máx. de pedidos agrupados por ruta (default 3). |
| `batch_wait_minutes` | Ventana de tiempo del batch (default 12 min). |

### 4.2. Geolocalizar clientes

Desde la ficha de contacto (`res.partner`), usar el botón de
geolocalización de `base_geolocalize` para obtener `partner_latitude` /
`partner_longitude`. Esto es **requisito** para que el sistema sugiera
automáticamente el POS más cercano.

### 4.3. Asignar grupos de seguridad

En **Ajustes > Usuarios y Compañías > Usuarios**, asignar en la categoría
**"Delivery Call Center"**:

- **Agente de Call Center**: crea/confirma pedidos.
- **Despachador / Logística**: gestiona rutas y repartidores (incluye permisos de Agente).
- **Administrador de Delivery**: configuración de sucursales + permisos de POS Manager (incluye los anteriores).

---

## 5. Flujo operativo

### 5.1. Agente de Call Center crea un pedido

1. Ir a **Delivery Call Center > Pedidos > Nuevo**.
2. Seleccionar `partner_id` → se autocompleta la dirección de entrega y se
   ejecuta `_auto_assign_pos()`:
   - Si el POS tiene **polígono** definido → se valida con *Ray-Casting*
     (`point_in_polygon`).
   - Si no, se usa **Haversine** contra `delivery_radius`.
   - Se asigna el POS más cercano dentro de cobertura y su
     `delivery_pricelist_id`.
3. Si es necesario, el agente puede **sobrescribir manualmente**
   `pos_config_id` (queda registrado como `assignment_method = manual`).
4. Agregar productos en el panel derecho (filtrados por
   `available_in_pos = True`); el precio se calcula según la
   `pricelist_id` asignada.
5. Click en **"Confirmar y Asignar Ruta"** (`action_confirm`):
   - Cambia estado a `confirmed`.
   - Dispara `_trigger_batch_assignment()` → batching automático.

### 5.2. Batching automático (`pos.delivery.route`)

Al confirmar un pedido:

- Se busca una ruta `draft` del **mismo POS**.
- Si existe y `order_count < max_orders` **y** `elapsed_minutes <
  batch_wait_minutes` → se añade el pedido a esa ruta (`state = assigned`).
- En caso contrario → se crea una **nueva ruta** con `timer_start = now()`.

Dos *crons* mantienen el flujo:

- `_cron_check_full_batches` (cada 2 min): cierra rutas que alcanzaron
  `max_orders` → `state = ready`.
- `_cron_auto_close_batches` (cada 5 min): cierra rutas cuyo
  `batch_deadline` (timer + `batch_wait_minutes`) expiró.

### 5.3. Envío a POS

`action_send_to_pos()` crea un `pos.order` en estado `draft` dentro de la
**sesión abierta** del POS asignado, con todas las líneas, impuestos y una
nota con la dirección/instrucciones de entrega. Puede ejecutarse:

- Individualmente desde el pedido (`pos.delivery.order`).
- En lote desde la ruta (`action_send_all_to_pos`).

### 5.4. Despachador (Kanban de Rutas)

En **Delivery Call Center > Control de Rutas**:

1. Asignar `driver_id` (empleado repartidor).
2. **"Marcar Listo"** (`action_mark_ready`) → `state = ready`.
3. **"Despachar"** (`action_dispatch`) → `state = en_ruta`; todos los
   pedidos de la ruta pasan a `en_ruta`.
4. **"Entregado"** (`action_complete`) → `state = completado`; los pedidos
   pasan a `delivered` y se intenta marcar la `pos.order` relacionada.

---

## 6. Modelos y campos clave

| Modelo | Campo | Tipo | Notas |
|---|---|---|---|
| `pos.config` | `delivery_radius`, `delivery_zone_polygon`, `delivery_pricelist_id`, `branch_latitude/longitude`, `max_batch_orders`, `batch_wait_minutes` | — | Configuración por sucursal |
| `res.partner` | `delivery_notes`, `preferred_pos_id` | — | Geolocalización vía `base_geolocalize` |
| `pos.delivery.order` | `name`, `partner_id`, `delivery_address_id`, `pos_config_id`, `pricelist_id`, `state`, `order_line_ids`, `delivery_route_id`, `distance_km`, `assignment_method` | — | Secuencia `PED/%(year)s/00001` |
| `pos.delivery.order.line` | `product_id`, `qty`, `price_unit`, `discount`, `price_subtotal` | — | Solo productos `available_in_pos = True` |
| `pos.delivery.route` | `name`, `driver_id`, `pos_config_id`, `state`, `order_ids`, `max_orders`, `timer_start`, `batch_deadline`, `batch_is_open` | — | Secuencia `RUT/%(year)s/0001` |

---

## 7. Notas de producción

- La fórmula de **Haversine** y el algoritmo **Ray-Casting** (punto en
  polígono) están implementados en `models/pos_delivery_order.py` sin
  dependencias externas (solo `math`).
- Las reglas multi-compañía (`ir.rule`) filtran `pos.delivery.order` y
  `pos.delivery.route` por `company_id`.
- El módulo usa la sintaxis moderna de Odoo 19: `<list>` en lugar de
  `<tree>`, `invisible="..."` con expresiones Python directas (sin
  `attrs`/`states`), y `<chatter/>` para el historial de mensajes.
