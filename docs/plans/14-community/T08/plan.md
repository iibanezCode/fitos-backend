# T08 · Limite por IP de cambios de handle y solicitudes (fitos-backend)

## Auditoria y base

Plan de T08 de `14-community` en `fitos-backend` (depende de T02), caso COM-078 y contrato `community-api` revision `b7232ea` (seccion de perfil: "At most 60 requests per minute per client IP across GET /community/profiles/{handle}, PUT /community/handle and POST /community/friend-requests; the next answers 429 rate_limited {retry_after_s}"). Decision D34 y hallazgo `fitos-backend-T02-F7267248...`, decidido `adapt`. Codigo leido: `app/security/throttle.py` (`ip_wait(key, limit=60, window=60)`, contador deslizante en memoria `ip_hits` por IP, reseteado por `reset()`), `app/community/router.py` (solo `get_profile_of` llama a `throttle.ip_wait`; `put_handle` y `post_friend_request` no) y `tests/test_com.py` (`test_profile_lookups_are_rate_limited_per_ip`, con `fake_clock`).

Hallazgo: el contador ya es unico por IP y no por ruta, de modo que basta que las dos rutas de escritura lo consulten para cumplir "across" las tres. No hace falta codigo nuevo en `throttle.py`.

## Decisiones locales

1. Reutilizar `throttle.ip_wait` y su contador compartido; sin contador nuevo ni constantes nuevas.
2. La comprobacion es la primera sentencia del handler: corre tras CSRF, autenticacion y el parseo del cuerpo (FastAPI) y antes de cualquier validacion de dominio o escritura, de modo que la llamada 61 no cambia nada. Las llamadas rechazadas antes (401, CSRF, 422 de cuerpo mal formado) no se cuentan.
3. El 429 es `{error:{code:"rate_limited", retry_after_s}}` (sin `scope`), igual que en el lookup. Se factoriza la comprobacion en una funcion pequena del router usada por las tres rutas; el 429 de las rutas de escritura no lleva las cabeceras `NO_STORE` (solo las del perfil, segun contrato).
4. Lectura del contrato sobre `scope`: la fila de `POST /community/friend-requests` lista `scope` (daily o target) solo para los limites de solicitudes; la frase de limite por IP del contrato fija `429 rate_limited {retry_after_s}` sin `scope`. Se implementa esa forma, igual que el lookup de perfil, y el test comprueba `retry_after_s` y que no existe `scope`. Un cliente web debe distinguir el limite por IP por la ausencia de `scope`; no se cambia el contrato.
5. Sin migracion ni datos persistidos (contador en memoria): cabeza `0020_reports` intacta, sin PostgreSQL efimero; `app/seed_demo.py` no cambia. En `put_handle` se fusiona la descripcion del 429 existente (`handle_change_too_soon or rate_limited`) en la misma clave. El 429 por IP no lleva `scope` (si lo llevan los 429 daily/target de `friends.send_request`); el test no depende de `scope`.

## Impacto y regresion

Cambian solo `app/community/router.py` y `tests/test_com.py`. Riesgo: tests existentes que hacen muchas llamadas de escritura desde el mismo cliente (IP de testclient) en la misma ventana simulada; el contador se resetea por test via `throttle.reset()`. Regresion declarada: `named()` hace un `PUT /community/handle`, que ahora cuenta un hit del contador compartido; por ello el test existente `test_profile_lookups_are_rate_limited_per_ip` (COM-022; 60 lookups esperando 404 y el 61 en 429) fallaria con el lookup 60 como hit 61. Se adapta en la fase `com_tests` llamando a `throttle.reset()` tras `named()`, sin tocar su nombre ni debilitar sus aserciones. Se ejecuta la suite `default` completa y se vigila el OpenAPI (`tests/test_*openapi*`) y `tests/test_com.py`.

## Phase write_limit

`put_handle` y `post_friend_request` reciben `request: Request` y llaman a la comprobacion compartida (`throttle.ip_wait(request.client.host if request.client else '')`), lanzando `ApiError(429,'rate_limited', retry_after_s=wait)` si es distinto de cero. El orden de dependencias garantiza que `current_member` se resuelve antes.

## Phase com_tests

Ademas, se adapta `test_profile_lookups_are_rate_limited_per_ip` (COM-022) con `throttle.reset()` tras `named()` (ver Impacto y regresion); mismo nombre, mismas aserciones.

COM-078: `test_handle_changes_and_friend_requests_are_rate_limited_per_ip`. Un miembro con handle `ana`; tras el preparado (`named()` ya consume un hit del contador compartido) el test llama a `throttle.reset()` para partir de cero; 30 `PUT /community/handle` con `ana` (200, sin cambio) y 30 `POST /community/friend-requests` a un handle desconocido (404) en el minuto actual, todos normales. La llamada 61 a PUT responde 429 `rate_limited` con `retry_after_s > 0`, el handle sigue siendo `ana` y no hay solicitudes creadas; la 62 a POST tambien responde 429 y sigue sin haber solicitudes. Tras avanzar el reloj mas de 60 segundos ambas rutas responden de nuevo con normalidad (200 y 404). Sin parametrizar.

## Task part COM-078

Contribucion de la tarea: el router aplica el limite por IP a las dos rutas de escritura; lo prueba el test anterior, enlazado en `verification_parts`.
