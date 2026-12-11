# T01 · Cliente de Open Food Facts y consulta por código (fitos-backend)

## Auditoría y base

Plan de T01 de `10de-open-food-facts` sobre `fitos-backend` `develop` (`dab6fc2`, cabeza de migraciones `0013_weekly_session_target`; esta tarea NO crea migración). Propose congelada en `fitos-docs` (`c3ef291`); contrato `food-search-api` pinchado en `4fa861d6146c2bf0a74ab11de914810007ccd8c4` (sha256 `e5b82574…7cae7e20`). `nutrition-api` ampliado (campos `source` `off`, `brand`, `barcode`, regla de ingredientes) lo implementa T04 y T01 no lo sincroniza. Casos: OFF-001 a OFF-005, OFF-009 a OFF-013, OFF-022 y OFF-023 (OFF-010, OFF-012, OFF-013, OFF-022 y OFF-023 tienen además punto web, fuera de esta tarea; aquí solo los tests de backend). Fuera de alcance: caché de producto y búsqueda (T02), copia local (T04), `cached: true`.

Código leído: `app/config.py` (clase `Settings` que lee el entorno al importar), `app/clock.py`, `app/errors.py` (`ApiError(status, code, **extra)` produce `{error: {code, ...}}`), `app/main.py`, `app/nutrition/foods.py` y `calc.py` (regla de coherencia de entradas rápidas), `app/security/csrf.py`, `app/ai/provider.py` (patrón de `httpx.Client` con transporte inyectable), `tests/conftest.py` (`fake_clock`, `client`), `tests/test_rtn.py` (`member_client`) y `tests/test_nut_access.py` (enumera las rutas `/api/nutrition` y exige 401).

## Decisiones locales y suposiciones (a confirmar en la revisión)

Decisiones de la propose que se aplican tal cual: D03, D04, D07, D08, D09 (solo la bandera), D16, D18, D20.

1. Forma de los errores: se mantiene el sobre del proyecto `{error: {code, ...}}` (el contrato dice `{code, reason, retry_after_s}` en plano, pero `auth-api` y `community-api` fijan ese sobre y `ApiError` lo produce siempre; es una divergencia declarada: se registra con `workflow.py finding` para que el web de T03 lea `error.*`): `503 {error: {code: 'off_unavailable', reason, retry_after_s}}` y `422 {error: {code: 'invalid_barcode'}}`, `404 {error: {code: 'product_not_found'}}`. La cabecera `Retry-After` se añade con un atributo `headers` opcional de `ApiError` y un cambio de una línea en el manejador de `app/errors.py`.
2. OFF-009 exige 401 en las tres rutas (producto, búsqueda, guardado) pero T01 solo implementa la de producto. T01 registra `GET /api/nutrition/off/search` y `POST /api/nutrition/foods/off` como marcadores mínimos: exigen sesión (y CSRF el POST) y después responden `501 not_implemented`; T02 y T04 los reemplazan. Es lo mínimo para que el caso sea comprobable sin inventar comportamiento de producto.
3. Qué cuenta como fallo del servicio (suben `n` y bloquean): timeout o fallo de conexión y `5xx` (con un reintento tras 1 s), y además sin reintento: respuesta ilegible (JSON inválido o no objeto) o cualquier otro `4xx` distinto de 404 y 429. Motivo `timeout` para timeout y conexión, `rate_limited` para 429, `error` para el resto. Si el segundo intento tras un `5xx` o timeout recibe `429`, no hay más reintentos: bloqueo por `Retry-After` sin tocar `n` y motivo `rate_limited`. Un `404` o `200` con `status` 0 es «no encontrado» (el servicio respondió: es un éxito de llamada y reinicia `n`); un `404` con cuerpo ilegible es fallo `error`.
4. Estado de la puerta: módulo con un cerrojo y los campos `failures`, `blocked_until`, `blocked_reason`, con la hora de `app.clock.now()` (los tests la mueven). Se llama si `now >= blocked_until`. `retry_after_s = max(1, ceil(restante))`. 429: bloqueo `Retry-After` (entero ≥ 1; ausente, inválido o fecha HTTP vale 30; máximo 300) sin cambiar `n`. Fallo normal: `n += 1` y bloqueo `min(5·2^(n-1), 60)`. Éxito (incluido no encontrado): `n = 0` y se limpia el bloqueo. El estado vive en el proceso (un worker); se documenta.
5. El segundo intento espera 1 s con una función `sleep` del módulo del cliente que los tests sustituyen por avanzar el reloj falso.
6. Timeout: plazo TOTAL por intento como dice el contrato: `httpx.Timeout(t)` por fase y además un plazo `time.monotonic()` de `t` segundos; la respuesta se lee con `client.stream` por trozos y, si se supera el plazo, se lanza `httpx.TimeoutException` (cuenta como timeout). Un test auxiliar (sin enlace a caso) comprueba un cuerpo que supera el plazo.
7. `FITOS_OFF_BASE_URL`, `FITOS_OFF_USER_AGENT` y `FITOS_OFF_TIMEOUT_SECONDS` se leen en cada llamada (no al importar) en `app/off/config.py`, sin tocar `app/config.py`. La URL base se normaliza sin barra final. El transporte se obtiene de una función `get_transport()` que devuelve `None` en producción y que los tests sustituyen por un `httpx.MockTransport`; `httpx.Client(trust_env=False, follow_redirects=False)` y solo cabeceras `User-Agent` y `Accept`; no se reenvía nada de la petición del miembro.
8. Mapeo del producto (contrato): `code` es el de la ruta; `name` es `product_name` recortado a 120 (cadena vacía si falta; el contrato no define el caso y la búsqueda de T02 omite esos productos); `brand` es la primera entrada de `brands` separada por comas, recortada y cortada a 120 caracteres, o `null` si queda vacía; `basis` es `ml` cuando el texto `quantity` recortado termina en `ml`, `cl` o `l` (mayúsculas indiferentes, espacios opcionales antes de la unidad), literalmente como el contrato y D08, sin exigir dígito (limitación conocida: un texto libre que acabe en «l» daría `ml`; se reporta como pregunta, no se cambia aquí); valores solo si son números finitos de 0 o más (se aceptan cadenas numéricas, que OFF a veces entrega, también para `serving_quantity`; un booleano nunca es número) redondeados a cuatro decimales, si no `null`; `serving_size` solo si `serving_quantity` > 0; `complete` y `missing` en el orden kcal, protein, carbs, fat; `coherence_warning` con la regla de entradas rápidas (`|kcal − (4p+4c+9f)| > 20 % de kcal`, solo con los cuatro valores); `source_url`, `attribution`; `saved_food_id` null y `cached` false.
9. Las rutas son `def` síncronas (cliente `httpx` bloqueante y espera de 1 s) con las mismas dependencias que `foods.py`. El código del módulo llama al reloj como `clock.now()` (`from app import clock`) para que `fake_clock` surta efecto.
10. Código válido: expresión `[0-9]{8}|[0-9]{12}|[0-9]{14}|[0-9]{13}` completa; sin recortar. La ruta sin código (`/products/`) también responde `422 invalid_barcode`; la autenticación se resuelve antes que la validación.

## Impacto y dependencias

Código nuevo en `app/off/` (config, client, product, router); `app/main.py` registra el router con dos líneas; `app/errors.py` gana `headers`. Sin migración ni cambios de modelos. Sin dependencias de otras tareas. No se toca `app/routines`, `app/workouts`, `app/catalog`, `seed_demo.py` ni Comunidad. `tests/test_nut_access.py` enumera las rutas `/api/nutrition` por OpenAPI y exigirá 401: las tres nuevas lo cumplen. `review_depends_on`: `client` y `product` son independientes entre sí; `route` depende de ambas; `contract` y `off_tests` dependen de `route`.

## Regresión y verificación

Suite `default` completa (`python -m pytest --junitxml=artifacts/backend-tests.xml`); vigilar `tests/test_nut_access.py`, `tests/test_auth_contract.py` (copias del contrato frente al lock) y los tests que usan `ApiError`. Los doce enlaces de `verification_parts` deben aparecer literalmente en el JUnit con classname `tests.test_off`. Ningún test usa red: todos inyectan un `httpx.MockTransport`; una fixture autouse del fichero hace `reset()` de la puerta antes y después de cada test y falla si se intenta crear un cliente sin transporte simulado. Tests auxiliares sin enlace a caso: otro `4xx` y respuesta ilegible dan `503 error`, `429` en el reintento, y plazo total.

## Phase client

`app/off/config.py`: `off_settings()` devuelve base URL, user agent y timeout leyendo el entorno. `app/off/client.py`: `OffUnavailable(ApiError)` (503, `off_unavailable`, `reason`, `retry_after_s`, cabecera `Retry-After`), `OffNotFound` interno, la puerta (decisión 4), `get_transport()`, `sleep(seconds)` y `fetch_json(path, params)` que comprueba la puerta, hace hasta dos intentos (decisión 3), actualiza la puerta y devuelve `(status_code, json)`; reutilizable por la búsqueda de T02. `reset()` limpia la puerta para tests. `app/errors.py`: `ApiError.headers = None` y el manejador pasa `headers=exc.headers`. Cubre OFF-001 a OFF-005.

## Phase product

`app/off/product.py`: `to_product(code, raw)` según la decisión 8, función pura sin red ni reloj, con `FIELDS` (la lista `fields` de la petición). Cubre OFF-010, OFF-011, OFF-022 y OFF-023.

## Phase route

`app/off/router.py` con prefijo `/api/nutrition`, `current_member` y `csrf_dependency` como el resto de nutrición: `GET /off/products/{code}` (y `/off/products/`) valida el código (422 antes de llamar), pide `{base}/api/v2/product/{code}.json?fields=code,product_name,brands,quantity,serving_quantity,nutriments`, devuelve `200 {…product, cached: false}`, `404 product_not_found` o `503`; los marcadores de la decisión 2. `app/main.py`: `include_router`. Cubre OFF-009, OFF-012 y OFF-013.

## Phase contract

Sincronizar `contracts/food-search-api.md` y la entrada de `contracts.lock` con la revisión `4fa861d` mediante el mecanismo del harness (no se edita el lock a mano si lo sincroniza). `nutrition-api.md` queda para T04. `tests/test_auth_contract.py` debe seguir verde.

## Phase off_tests

`tests/test_off.py`, classname `tests.test_off`: fixtures con `fake_clock`, `sleep` que avanza el reloj, transporte simulado que registra (instante, método, ruta, cabeceras) y devuelve respuestas guionizadas, sembrado de la sesión con `member_client`, y las fixtures sintéticas de `food-search-api` (`8410000001013`, `…020`, `…037`, `…044`). Un test sin parametrizar por caso, con los nombres exactos de los puntos:

- OFF-001 `test_every_request_to_the_service_carries_the_explicit_user_agent`: agente «FitOS/0.1 (test)» por entorno; una GET a `/api/v2/product/8410000001013.json` con esa cabecera y sin `cookie`, `authorization` ni identificador del miembro.
- OFF-002 `test_the_service_url_comes_from_fitos_off_base_url`: `off_settings()` dos veces (con y sin variable) y la petición real de la ruta llega al host simulado.
- OFF-003 `test_a_timeout_is_retried_once_and_then_reported_as_unavailable`: dos intentos separados 1 s, 503 `timeout` con `retry_after_s` 5.
- OFF-004 `test_a_429_is_honored_for_its_retry_after_seconds`: 20 s, a +10 s sin petición con 10 y a +21 s se llama.
- OFF-005 `test_repeated_failures_back_off_at_5_10_and_20_seconds`: 500 con dos intentos por llamada, 5/10/20, sin peticiones durante la espera, y tras un éxito el siguiente fallo vuelve a 5.
- OFF-009 `test_the_open_food_facts_routes_require_a_session`: producto, búsqueda y guardado sin sesión dan 401 y no se llama al servicio.
- OFF-010 `test_a_product_is_found_by_its_barcode`, OFF-011 `test_a_liquid_product_is_per_100_ml`, OFF-012 `test_an_unknown_code_is_not_found_and_not_cached` (dos 404 y dos peticiones), OFF-013 `test_a_malformed_barcode_is_rejected_without_calling_the_service` (los cuatro inválidos con 422 y cero peticiones; los cuatro válidos pasan la validación), OFF-022 `test_an_incomplete_product_is_labeled_and_keeps_its_gaps`, OFF-023 `test_values_that_do_not_add_up_are_flagged` (900 kcal frente a 125 y 372 frente a 351.8).
