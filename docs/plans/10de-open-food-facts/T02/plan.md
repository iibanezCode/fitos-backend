# T02 · Caché de producto de 24 h y búsqueda por nombre o marca (fitos-backend)

## Auditoría y base

Plan de T02 de `10de-open-food-facts` sobre `fitos-backend` `develop` (`f782c4b`, cabeza de migraciones `0016_friend_requests`). Propose congelada en `fitos-docs` (revisión `5701ae9`); contrato `food-search-api` pinchado en `4fa861d` (ya sincronizado por T01 en `contracts/` y `contracts.lock`; esta tarea no lo cambia). Casos: OFF-006, OFF-007, OFF-008, OFF-015 a OFF-021 (OFF-018, OFF-019 y OFF-021 tienen además punto web, fuera de esta tarea). Fuera de alcance: copia local `POST /nutrition/foods/off` (T04, queda como marcador 501), `saved_food_id` (siempre `null` aquí).

Código leído: `app/off/{config,client,product,router}.py` (T01), `app/errors.py`, `app/db.py` (`get_db`), `app/models.py`, `app/seed_demo.py` (`reset`), `tests/test_off.py` (fixture autouse con transporte simulado, `Off`, `found`), `tests/test_migrations.py`, `tests/test_exc.py` (asertan la cabeza de migraciones), `tests/test_dem.py`.

## Decisiones locales y suposiciones

Se aplican tal cual D04, D05, D06, D08, D16, D18, D20.

1. Tabla `off_product_cache(code String(14) PK, product JSON not null, fetched_at timestamptz not null)`. Guarda el objeto `product` de OFF tal como llegó (solo datos públicos), no el producto mapeado: el mapeo `to_product` se aplica al servir, así cambiar una regla de mapeo no deja datos viejos. No tiene `member_id`, no se exporta ni se borra con el miembro (D20); por tanto `seed_demo.reset` no cambia.
2. Frescura: una entrada es válida si `0 <= now - fetched_at < 24 h` (una fecha futura no es fresca) (reloj de la aplicación, `clock.now()`; `fetched_at` se normaliza con `clock.aware()` porque SQLite lo devuelve sin zona; `store()` hace `commit`, ya que `get_db` no lo hace). A las 24 h exactas o más se vuelve a pedir y se reescribe (upsert por `code`). `cached: true` solo cuando se sirve de la caché. Un fallo del servicio con una entrada vieja responde 503 y no sirve la entrada. Un producto no encontrado no se cachea y no borra ni toca una entrada existente.
3. Solo la consulta por código escribe la caché; la búsqueda nunca lee ni escribe en ella (OFF-008).
4. Búsqueda: `q` y `page` se leen como texto para dar errores propios. `q` recortado de 2 a 100 caracteres, si no `422 invalid_query`; `page` debe ser `[0-9]+` y >= 1 (por defecto 1), si no `422 invalid_page`; se valida primero `q`, y ambos antes de cualquier petición. Petición: `GET /cgi/search.pl` con `search_terms`, `search_simple=1`, `action=process`, `json=1`, `page`, `page_size=20` y `fields` (los de `FIELDS`), por `client.fetch_json` (mismo cliente, reintento y backoff).
5. Respuesta: `total` es el `count` de OFF (entero >= 0; admite número o texto numérico); `has_more = page * 20 < total`; `items` mantiene el orden de OFF y omite productos sin `code` o sin `product_name` no vacío tras recortar; `total` no se ajusta. Si `products` no es una lista o `count` no es un entero válido, la respuesta es ilegible: es un fallo `error` del servicio (sube `n`, bloquea con `min(5·2^(n-1), 60)`) y responde `503 off_unavailable`, nunca una lista vacía. Para que `n` escale y no se reinicie, `client.fetch_json` gana un parámetro opcional `validate(data)` que se ejecuta ANTES de `gate.reset()`; si devuelve falso se trata como respuesta ilegible (`_Failure('error', False)`, sin reintento) por el mismo camino de fallo. Un test auxiliar comprueba el escalado 5, 10 con respuestas ilegibles repetidas.
6. Sobre del 503 y los demás errores: el de T01 (`{error: {code, reason, retry_after_s}}`, cabecera `Retry-After`); no se inventa otro. El texto del contrato (cuerpo plano) se corregirá en una review ya anotada.
7. Migración `0017_off_product_cache` encadenada tras `0016_friend_requests`, una sola cabeza; se actualizan las aserciones de cabeza de `tests/test_migrations.py` y `tests/test_exc.py` (y las que fallen). Se prueba además en un PostgreSQL 17 efímero real (`upgrade head`, `downgrade -1`, `upgrade head`).

8. Efecto en tests de T01: con la caché, una segunda consulta del mismo código ya no llama al servicio. `test_repeated_failures_back_off_at_5_10_and_20_seconds` (OFF-005) consulta AVENA con éxito y luego con el servicio caído; se adapta avanzando el reloj 25 h tras el éxito (antes de `mode['up'] = False`), de modo que la entrada esté caducada y la consulta vuelva a llamar al servicio; la semántica de OFF-005 (el siguiente fallo espera 5 s tras un éxito) no cambia. Cualquier otro test de T01 que repita un código se adapta igual (reloj, o servicio caído, o código distinto) sin cambiar su intención; la fixture autouse también vacía `off_product_cache` implícitamente porque cada test usa una base nueva.
9. Robustez (notas del verificador): `page` con más de 9 dígitos es `422 invalid_page`; antes de guardar en la caché se serializa el producto con `json.dumps(..., allow_nan=False)` y, si falla (NaN o Infinity), el producto se sirve sin cachearlo.

10. Elementos defectuosos de `products`: un elemento que no es objeto, o cuyo `code` no es texto no vacío tras recortar (un `code` numérico no se acepta), o sin `product_name` de texto no vacío tras recortar, se omite sin tocar `total`. `count` debe ser un entero JSON (no booleano) o un texto de dígitos; un decimal (45.0), un negativo o un booleano es respuesta ilegible (503 `error`). Un test auxiliar sin enlace a caso cubre elementos que no son objeto y código numérico.

## Impacto y dependencias

Depende de T01 (integrada). Toca `app/models.py`, `app/off/router.py`, `app/off/client.py` (parámetro opcional `validate`) y ficheros nuevos; sin cambios en `app/main.py` (el router ya está registrado) ni `seed_demo.py`. Rutas `/api/nutrition/off/search` ya exigen sesión (OFF-009 de T01 sigue verde). `review_depends_on`: `cache` depende de `schema`; `search` es independiente de la caché; `off_tests` depende de `cache` y `search`.

## Regresión y verificación

Suite completa `default`. Vigilar `tests/test_off.py` (T01), `tests/test_nut_access.py`, `tests/test_dem.py` (tablas con `member_id`) y los tests de migraciones. Los diez enlaces de `verification_parts` aparecen literalmente en el JUnit con classname `tests.test_off`. Dato persistido: la migración tiene un test con datos previos (`tests.test_migrations`) enlazado en la fase `schema`. Ningún test usa red.

## Phase schema

Modelo `OffProductCache` en `app/models.py` y migración `alembic/versions/0017_off_product_cache.py` (`revision` = nombre del fichero, `down_revision` `0016_friend_requests`; `sa.JSON` para ser portable entre SQLite y PostgreSQL). `downgrade` borra la tabla. Test `test_the_off_product_cache_migration_keeps_existing_data` en `tests/test_migrations.py`: parte de `0016_friend_requests` con miembros, sesiones y rutinas, sube a head, comprueba que las filas previas son idénticas, la tabla existe y es insertable, y luego hace `downgrade` a `0016_friend_requests` (la tabla desaparece y las filas previas siguen) y vuelve a subir a head. La aserción de `down_revision` de la cabeza en `tests/test_migrations.py` (línea ~497) pasa a `0016_friend_requests`. Se actualizan las aserciones de cabeza.

## Phase cache

`app/off/cache.py`: `get_fresh(db, code)` y `store(db, code, raw)` (upsert; ante colisión concurrente por clave primaria se reintenta como actualización). `app/off/router.py`: la consulta por código mira la caché fresca (`cached: true`, sin petición), si no pide a OFF, cachea solo un producto encontrado y devuelve `cached: false`. Cubre OFF-006 y OFF-007.

## Phase search

`app/off/search.py` con la validación y el mapeo de la decisión 4 y 5; `app/off/router.py` sustituye el marcador de `GET /off/search`; `app/off/client.py` gana el parámetro `validate` de `fetch_json`. Cubre OFF-015 a OFF-021 y OFF-008 (lado búsqueda).

## Phase off_tests

En `tests/test_off.py`, un test sin parametrizar por caso con los nombres exactos:

- OFF-006 `test_a_found_product_is_cached_for_24_hours`: consulta a las 10:00, a +23:59 `cached: true` sin petición nueva, a +24:01 nueva petición, `cached: false` y caché refrescada (una tercera consulta inmediata es `cached: true`).
- OFF-007 `test_an_old_cached_product_is_not_served_when_the_service_fails`: entrada de hace 25 h, servicio con 500, 503 `off_unavailable` y sin producto en el cuerpo.
- OFF-008 `test_searches_are_never_cached`: dos búsquedas «avena» = dos peticiones; luego consulta de un código encontrado = otra petición a `/api/v2/product/`.
- OFF-015 `test_a_search_returns_products_in_the_service_order`: tres productos, `query` avena, `page` 1, `page_size` 20, `total` 3, `has_more` false, orden de OFF, el último `complete` false.
- OFF-016 `test_a_search_matches_the_brand`: `search_terms` «Marca Ejemplo», `page_size` 20 y marca en cada item.
- OFF-017 `test_a_search_is_paged_by_20`: count 45; página 1 con 20 y `has_more` true, página 3 con 5 y false; páginas 0 y x dan 422 `invalid_page` sin petición.
- OFF-018 `test_a_query_shorter_than_2_or_longer_than_100_characters_is_rejected`: vacío, «a» y 101 caracteres, 422 `invalid_query`, cero peticiones.
- OFF-019 `test_a_search_with_no_products_is_empty_and_not_unavailable`: 200, `items` vacío, `total` 0.
- OFF-020 `test_products_with_no_name_or_code_are_left_out`: cuatro productos con count 4, dos items, `total` 4.
- OFF-021 `test_an_unavailable_service_is_never_an_empty_search`: timeout, 503 `off_unavailable` con `reason` `timeout`.

Auxiliares sin enlace a caso: respuesta de búsqueda ilegible da 503 `error` y repetida escala 5 y 10 s; la búsqueda no escribe en la caché.
