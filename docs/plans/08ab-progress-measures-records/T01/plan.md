# T01 · Medidas corporales (fitos-backend)

## Auditoría y base

Plan de T01 de `08ab-progress-measures-records` sobre `fitos-backend` `develop` (cabeza de migraciones `0011_routine_lifecycle`), con la propose congelada en `fitos-docs` (`9b7af3b`, decisiones en `8ecbeba`). Contrato `progress-api` pinchado en `e9a82058be9ffd982cc8f31cb0157705c31c3c7d` (sha256 `5d5754f942a654d72a2dd17ad2a0794b44c291ddd0c0615063526ef141a1d4af`), sección «Body measurements». Casos: BDY-001 a BDY-011 (BDY-001 y BDY-004 son puntos de contrato compartido; aquí solo los tests de productor). Sin dependencias. No se tocan récords, objetivo semanal ni racha (T02 en adelante) ni `GET /progress/week`.

Código leído: `app/models.py` (patrón `NutritionTarget`: `Uuid`, `Numeric`, índice único), `app/progress/{router,service,schemas}.py` (`local_zone` y reloj `clock.now`), `app/errors.py` (`ApiError(status, code, **extra)` produce `{error: {code, ...}}`; un `RequestValidationError` genérico da 422 `invalid_request`), `app/main.py`, `alembic/versions/0011_routine_lifecycle.py`, `tests/test_migrations.py`, `tests/test_progress_*.py`, `tests/test_rtn.py` (fixture `member_client` y flujo de segundo miembro), `tests/conftest.py`, `contracts.lock`.

## Decisiones de alcance (congeladas; no se reabren)

D11 límites (peso 20.0–500.0 kg, cintura 30.0–300.0 cm, un decimal, nota ≤ 200, una por fecha, nunca posterior a hoy local); D12 fórmulas de tendencia y de cambio a 14 días; D05 sin auditoría de ediciones o borrados; D06 ventana de 90 días; D15 nombres de test exactos. Fechas siempre en la zona horaria del miembro (`progress.service.local_zone`; Europe/Madrid si es inválida). Datos propios por miembro: ajena o inexistente da 404.

## Suposiciones de este plan (a confirmar en la revisión)

1. Validación manual del cuerpo: una dependencia `async def` (`raw_body`) lee el cuerpo crudo con `json.loads(parse_float=Decimal)` y devuelve el objeto o un marcador de JSON inválido sin lanzar; las rutas del router siguen siendo `def` síncronas con `Session`, así no se bloquea el bucle de eventos. La dependencia no valida nada, por lo que `current_member` (401) y el 404 por id ajeno se resuelven en el manejador antes de cualquier 422. Las escrituras producen siempre `422 invalid_measurement {fields: [{field, code}]}`, nunca `invalid_request`.
   - `date` ausente, `null` o vacío: `required`; texto no ISO `YYYY-MM-DD` o tipo equivocado: `range`; posterior a hoy local: `future_date`.
   - `weight_kg` y `waist_cm`: ausente o `null` es `required` solo para `weight_kg` (para `waist_cm` es `null` válido); un booleano, texto u otro tipo no numérico es `range`. Un entero JSON es un número válido.
   - Decimales: se compara el valor, no los dígitos escritos: `value == value.quantize(Decimal('0.1'))`; así `78.40` y `78` son válidos y `78.45` es `decimals`; la notación científica (`1e1`) se acepta si su valor es válido. Precedencia por campo: primero `range` y, solo si el valor está en rango, `decimals` (500.05 y 19.95 dan `range`).
   - `note`: ausente o `null` es válido y se guarda `null`; una cadena se recorta de espacios y una cadena vacía tras recortar se guarda como `null`; más de 200 caracteres (tras recortar) es `too_long`; un valor que no es cadena es `range`.
   - JSON sintácticamente inválido o cuerpo que no es objeto: `422 invalid_measurement` con `required` para `date` y `weight_kg`.
2. Un campo por código: cada campo defectuoso aparece una vez con su primer código; el orden de `fields` es date, weight_kg, waist_cm, note.
3. Precedencia en `POST`/`PUT`: 422 antes que 409; en `PUT`, 404 (ajena, inexistente o id no UUID) antes que 422 y 409.
4. `PUT` con la misma fecha de la propia medida no es conflicto (`409` solo si la fecha pertenece a otra).
5. Una carrera de dos `POST` a la vez para la misma fecha se resuelve con el índice único: el `IntegrityError` se traduce a `409 measurement_exists` con el id existente.
6. Los promedios de tendencia y de `delta_14d_kg` se calculan sobre todas las medidas guardadas hasta 13 días antes del inicio de la ventana de 90 días (los puntos de tendencia solo existen para fechas dentro de la ventana, pero su media puede usar medidas previas a `from`); `count` y `waist_chart` solo cuentan la ventana. Se elige así porque el contrato define la media como «las medidas de los 7 (o 14) días que terminan en esa fecha».
7. `change_kg` se calcula con los valores de tendencia ya redondeados a un decimal (último punto publicado menos primero), de modo que coincide con lo que el cliente ve; `delta_14d_kg` usa pesos de un decimal. Redondeo a un decimal con `Decimal.quantize` (ROUND_HALF_UP) sobre la media exacta; `-0.0` se normaliza a `0.0`.
8. Los valores `weight_kg` y `waist_cm` se almacenan como `Numeric(4, 1)` y se serializan como número JSON (float); `date` como `YYYY-MM-DD`.
9. Ventana de 90 días locales: `from = today - 89`, `to = today` (90 días contando hoy). `GET /measurements` usa la misma ventana.

## Impacto y dependencias

Migración `0012_body_measurements` (sigue a `0011_routine_lifecycle`; T02 encadenará `0013`), modelo `BodyMeasurement`, módulos nuevos `app/progress/measurements.py` y `app/progress/body.py`, esquemas y rutas en el router de progreso (mismo `csrf_dependency`, autenticación `current_member`), copia de `progress-api.md` y `contracts.lock`, y pruebas. `GET /progress/week` y `/sessions/today` no cambian.

`review_depends_on`: `schema` es independiente; `body_api` depende de `schema`; `contract` depende de `body_api` porque describe su superficie; `bdy_tests` depende de `body_api` (una prueba nueva no altera código de producción).

## Regresión y verificación

Suite `default` completa (`python -m pytest --junitxml=artifacts/backend-tests.xml`); vigilar `tests/test_migrations.py`, `tests/test_progress*.py`, `tests/test_auth_contract.py` y `tests/test_rtn_openapi.py`. Los once enlaces de `verification_parts` deben aparecer literalmente en el JUnit con classname `tests.test_bdy`. Comprobar con Alembic una única cabeza (`0012_body_measurements`).

## Phase schema

`alembic/versions/0012_body_measurements.py` con `revision = '0012_body_measurements'`, `down_revision = '0011_routine_lifecycle'`. `upgrade` crea `body_measurements`: `id` Uuid PK, `member_id` Uuid FK `members.id` no nulo (índice), `date` Date no nulo, `weight_kg` Numeric(4,1) no nulo, `waist_cm` Numeric(4,1) nulo, `note` String(200) nulo, `created_at` y `updated_at` DateTime(timezone) no nulos, e índice único `uq_body_measurements_member_date` en `(member_id, date)`. `downgrade` elimina índice y tabla. En `app/models.py` se añade `BodyMeasurement` con los mismos tipos (`created_at` por defecto `clock.now`, `updated_at` con `onupdate`).

Estado anterior y transformación: existen miembros y demás tablas con datos; no hay tabla de medidas; la migración solo crea la tabla vacía y no reescribe ninguna fila. Test con datos existentes `tests.test_migrations::test_body_measurements_migration_keeps_existing_data`: base SQLite temporal, subir a `0011_routine_lifecycle`, insertar con SQL un miembro y una rutina, subir a `head`, comprobar que esas filas siguen idénticas, que `body_measurements` existe vacía con su índice único, que el único `head` es `0012_body_measurements`, y que bajar a `0011_routine_lifecycle` y volver a subir conserva las filas existentes.

## Phase body_api

`app/progress/measurements.py`: `local_today(member)` (con `clock.now` y `local_zone`), `parse(raw, today)` que valida y devuelve `(valores, errores)` según las suposiciones 1 y 2, `list_recent`, `create`, `update`, `delete`, con `owned` (filtra `member_id`; 404 `not_found` para id ajeno, inexistente o no UUID). `create` y `update` comprueban `measurement_exists` con el id de la medida existente y capturan `IntegrityError`.

`app/progress/body.py`: `body_summary(db, member)` calcula `from`, `to`, `count`, `latest` (mayor fecha global, no la creada más tarde), `trend` (para cada fecha de medida en la ventana: media de las medidas en `[d-6, d]` si hay al menos tres; si no, media de `[d-13, d]` si hay al menos tres; si no, sin punto), `trend_window_days` (7 si todos los puntos usan 7, 14 si alguno usa 14, `null` sin tendencia), `change_kg` (último menos primero con al menos dos puntos), `waist_chart` (al menos tres medidas con cintura en la ventana) y `delta_14d_kg` (última menos la más antigua de las medidas de `[today-13, today]`, solo con al menos tres, redondeado a un decimal).

`app/progress/schemas.py`: modelos de respuesta (`Measurement`, `MeasurementList`, `BodyProgress`). `app/progress/router.py`: `GET/POST /measurements` (201), `PUT /measurements/{id}` (200), `DELETE /measurements/{id}` (204) y `GET /progress/body`, bajo el prefijo `/api` existente; las rutas de escritura leen `await request.body()` y no usan un modelo de cuerpo. `app/main.py` ya incluye el router de progreso, de modo que no cambia salvo que haga falta importar el módulo.

## Phase contract

El contrato `session-api` también figura en la propose en `e9a8205`, pero su cambio (`new_records`) pertenece a T03 y T01 no lo implementa: T01 no lo sincroniza y deja `session-api` y su entrada del lock como están (`test_contract_copies_match_the_lock` sigue coherente al cambiar solo la entrada de progress-api). Si el harness exige sincronizar ambos, se registrará un finding y se reportará. Sincronizar `contracts/progress-api.md` y la entrada `progress-api.md` de `contracts.lock` con `e9a82058be9ffd982cc8f31cb0157705c31c3c7d` (sha256 `5d5754f9…4af`) mediante el mecanismo del harness; no se edita el lock a mano si el harness lo sincroniza. Como las escrituras no usan modelo de cuerpo, las rutas declaran `openapi_extra` con el `requestBody` (`required: true`, objeto con `date`, `weight_kg`, `waist_cm`, `note`) y `responses` explícitas 201/200/204/404/409/422. `tests/test_progress_openapi.py` afirma las rutas, el `requestBody.required` de POST y PUT y los códigos 200/201/204/404/409/422. `tests/test_auth_contract.py` debe seguir verde.

## Phase bdy_tests

`tests/test_bdy.py`, classname `tests.test_bdy`, usa `member_client`, `fake_clock` fijando hoy a `2026-01-15 12:00 UTC` y un segundo cliente para BDY-006. Un test por caso con el nombre exacto de la propose:
- BDY-001 `test_a_measurement_is_saved`: 201 con 78.4, 84.0 y «en ayunas» para una fecha de la semana; aparece primero en `GET /measurements` (newest first).
- BDY-002 `test_a_date_holds_one_measurement`: segundo POST de la misma fecha da 409 `measurement_exists` con el id de la primera, que no cambia.
- BDY-003 `test_an_invalid_measurement_is_rejected`: sin peso (`required`), 19.9 y 500.1 (`range`), 78.45 (`decimals`), cintura 29.9 (`range`), nota de 201 (`too_long`), mañana en la zona del miembro (`future_date`); 422 con `fields` y nada guardado. Incluye un caso con zona Pacific/Kiritimati para probar la fecha local.
- BDY-004 `test_a_measurement_can_be_edited`: cambio a 78.6 y fecha de hace tres días da 200; mover a ayer da 409 y no cambia nada.
- BDY-005 `test_a_measurement_can_be_deleted_after_confirming`: DELETE da 204, deja historial, `GET /progress/body` y gráfica; un segundo DELETE da 404. La confirmación es de la web; en backend se prueba que sin llamar a DELETE no se borra nada.
- BDY-006 `test_another_member_s_measurements_are_unreachable`: PUT y DELETE de otro miembro dan 404 y la medida no cambia; el otro miembro no la ve en el listado.
- BDY-007 `test_the_latest_measurement_is_the_most_recent_date`: guardada ayer y luego hace tres días; `latest` es la de ayer.
- BDY-008 `test_the_trend_appears_at_the_third_measurement`: 80,79,78,77,76 en cinco días; con dos, `trend` es `null`; con cinco, puntos 79.0, 78.5, 78.0, ventana 7, cambio -1.0.
- BDY-009 `test_the_trend_falls_back_to_14_days`: hace 12, 9 y 2 días; un punto 79.0 en hace 2 días, ventana 14, cambio `null`.
- BDY-010 `test_hoy_gets_a_simple_14_day_change`: 82.0 (-20), 81.0 (-13), 80.0 (-7), 79.0 (0); cambio -2.0; segundo miembro con dos medidas en 14 días da `null`.
- BDY-011 `test_the_waist_chart_needs_three_values`: dos con cintura y una sin da `false`; tras añadir cintura a la tercera, `true`.
Además tests auxiliares que no se enlazan: 401 sin sesión, id no UUID, y PUT a la propia fecha.
