# T02 · Objetivo semanal y racha de entrenamiento (fitos-backend)

## Auditoría y base

Plan de T02 de `08ab-progress-measures-records` sobre `fitos-backend` `develop` (`a2fb304`, cabeza de migraciones `0012_body_measurements` de T01). Contrato `progress-api` ya pinchado en `e9a82058be9ffd982cc8f31cb0157705c31c3c7d` en `contracts/progress-api.md` y `contracts.lock` (sección «Weekly session target and streak»), de modo que no hay cambio de contrato local. Casos TRP-001 a TRP-009 (TRP-002 es punto de contrato compartido `progress-api`; aquí solo el test de productor). Sin dependencias de otras tareas. Fuera de alcance: récords, progresión, volumen semanal y `new_records` (T03), seed con datos (T04) y `GET /progress/week` (queda intacto).

Código leído: `app/progress/{service,router,schemas,measurements}.py` (`local_zone`, `local_window`, `week_progress`, `raw_body`), `app/history/service.py` (`visible()`: sesión terminada y no borrada), `app/models.py` (`NutritionTarget` y `BodyMeasurement` como patrón), `alembic/versions/0012_body_measurements.py`, `app/seed_demo.py` (`reset`), `tests/test_migrations.py`, `tests/test_dem.py` (`test_reset_covers_every_table_with_a_member_id`), `tests/test_progress.py` (helper `at`, sesiones de zona) y `tests/test_bdy.py`.

## Decisiones de alcance (congeladas; no se reabren)

D09 objetivo entero 1-14, 3 por defecto, almacenado con el lunes desde el que aplica; D10 la racha cuenta semanas completas cumplidas consecutivas, sin semana de gracia, la semana actual nunca cuenta y las semanas anteriores a la primera sesión no cuentan como cumplidas; D14 todas las rutas en `progress-api` y `GET /progress/week` sin cambios; D15 nombres de test exactos con classname `tests.test_trp`.

## Suposiciones de este plan (a confirmar en la revisión)

1. Modelo `WeeklySessionTarget(id, member_id, effective_from: date, sessions_per_week: int, created_at, updated_at)` con índice único `(member_id, effective_from)`. El objetivo vigente de una semana con lunes `M` es la fila de mayor `effective_from <= M`, o 3 si no hay ninguna. Los datos existentes no se migran: un miembro sin filas tiene 3.
2. Lunes y semanas: se calculan en la zona del miembro con `progress.service.local_zone` y el reloj `clock.now`, igual que `week_progress`. `PUT` guarda `effective_from` = lunes de la semana actual + 7 días.
3. Un segundo `PUT` antes de ese lunes reemplaza al primero: dentro de la misma transacción se borran las filas con `effective_from` posterior al lunes actual (también cubre un cambio de zona entre dos `PUT`, que podría dejar un pendiente con otra fecha) y se inserta la nueva. Si el valor pedido es igual al objetivo vigente esta semana, no se inserta fila y `next` queda `null` (no hay cambio pendiente; esto deja «volver atrás» un cambio pendiente sin crear un cambio vacío). La respuesta del `PUT` tiene el mismo cuerpo que `GET`.
4. `GET /training/target` devuelve `{sessions_per_week, next}`: `sessions_per_week` es el objetivo de la semana actual; `next` es `{sessions_per_week, effective_from}` de la fila con `effective_from` posterior al lunes actual (la de mayor fecha), o `null`.
5. Validación de `PUT` con la misma técnica que T01: la dependencia `raw_body` (`json.loads(parse_float=Decimal)`) lee el cuerpo sin validar; solo es válido un entero JSON (no booleano) de 1 a 14. Ausente, `null`, 0, 15, 2.5, `4.0`, texto, booleano, JSON inválido o cuerpo que no es objeto dan `422 invalid_target` y no cambian nada. 401 antes que 422.
6. Racha: se leen las sesiones visibles del miembro (`visible()`, terminadas y no borradas), se convierte cada `started_at` a fecha local en la zona actual del miembro y se agrupan por lunes. Se recorre desde la semana de la primera sesión hasta la última semana completa (lunes actual - 7), así las semanas anteriores a la primera sesión no se cuentan como cumplidas (no entran en el recorrido y rompen la cadena antes de la primera sesión). Una semana está cumplida si `sesiones >= objetivo vigente de su lunes`; una semana sin sesiones en medio cuenta como no cumplida. `current_weeks` es la longitud de la racha que acaba en la última semana completa (0 si no se cumplió o no hay semanas completas); `best_weeks` es la racha cumplida más larga. Todo se recalcula al leer; no se guarda nada, de modo que el borrado, el cambio de zona y el cambio de objetivo se reflejan en la lectura siguiente. «Sesión» usa el mismo criterio que `week_progress` (sesión visible distinta), no sus series.
7. `GET /progress/training` reutiliza `service.week_progress` para `week_start`, `week_end`, `sessions` y `volume_kg`, añade `active_days` (fechas locales distintas con sesión visible en la semana actual), `target` (los mismos `sessions_per_week` y `next` que `GET /training/target`) y `streak`. `GET /progress/week` no se modifica.
8. `reset` de `app/seed_demo.py` gana `delete(WeeklySessionTarget)` antes de borrar los miembros: cambio mínimo y necesario para `test_reset_covers_every_table_with_a_member_id` (misma regresión que corrigió T01). No se añaden datos al seed (T04).
9. Contrato: no se toca `contracts/` ni `contracts.lock` (ya en `e9a8205`); las rutas nuevas usan `responses` y `openapi_extra` con `requestBody` y los códigos 200/422.

## Impacto y dependencias

Migración `0013_weekly_session_target` (revision id `0013_weekly_session_target`, `down_revision = '0012_body_measurements'`), modelo nuevo, módulos `app/progress/target.py` y `app/progress/streak.py`, esquemas y tres rutas en el router de progreso (mismo `csrf_dependency` y `current_member`), una línea en `reset` del seed y pruebas. `GET /progress/week` y `/sessions/today` no cambian.

`review_depends_on`: `schema` independiente; `target_api` depende de `schema`; `training_progress` de `schema` y `target_api` (reutiliza el cálculo del objetivo vigente); `trp_tests` de ambas.

## Regresión y verificación

Suite `default` completa (`python -m pytest --junitxml=artifacts/backend-tests.xml`); vigilar `tests/test_migrations.py`, `tests/test_dem.py`, `tests/test_progress*.py`, `tests/test_auth_contract.py`. Los nueve enlaces de `verification_parts` deben aparecer literalmente en el JUnit con classname `tests.test_trp`. Con Alembic, una única cabeza `0013_weekly_session_target`.

## Phase schema

`alembic/versions/0013_weekly_session_target.py` crea `weekly_session_targets`: `id` Uuid PK, `member_id` Uuid FK `members.id` no nulo (índice `ix_weekly_session_targets_member_id`), `effective_from` Date no nulo, `sessions_per_week` Integer no nulo, `created_at` y `updated_at` DateTime(timezone) no nulos, e índice único `uq_weekly_session_targets_member_week` en `(member_id, effective_from)`; `downgrade` los elimina. `WeeklySessionTarget` en `app/models.py` con los mismos tipos (`created_at`/`updated_at` con `clock.now`). `reset` en `app/seed_demo.py` añade `delete(WeeklySessionTarget).where(member_id.in_(ids))` junto a las demás tablas hijas.

Estado anterior y transformación: ya existen miembros y demás datos y no hay tabla de objetivos; la migración solo crea la tabla vacía, no escribe ni reescribe filas y no rellena objetivos. Test con datos existentes `tests.test_migrations::test_weekly_session_target_migration_keeps_existing_data`: base SQLite temporal, subir a `0012_body_measurements`, insertar con SQL un miembro y una rutina, subir a `head`, comprobar que esas filas siguen idénticas, que la tabla existe vacía con su índice único, que el único `head` es `0013_weekly_session_target`, que bajar a `0012_body_measurements` y volver a subir conserva las filas. Hay que actualizar `test_body_measurements_migration_keeps_existing_data`, que afirma que el único head es `0012_body_measurements`: pasa a comprobar que `0013_weekly_session_target` desciende de `0012_body_measurements` y que hay una sola cabeza (la `0013`).

## Phase target_api

`app/progress/target.py`: `DEFAULT = 3`, `monday(member)` (lunes local de hoy), `target_for(db, member, monday)` (objetivo vigente de una semana), `read(db, member)` -> `{sessions_per_week, next}` y `change(db, member, raw)` con la validación de la suposición 5 y el reemplazo de la suposición 3. `app/progress/schemas.py`: `PendingTarget`, `Target`. `app/progress/router.py`: `GET /training/target` y `PUT /training/target` (200, `responses={422: invalid_target}`, `openapi_extra` con `requestBody` requerido) bajo `/api`; la ruta es `def` síncrona y usa `raw_body` como dependencia. Un `ApiError(422, 'invalid_target')` produce `{error: {code: 'invalid_target'}}`.

## Phase training_progress

`app/progress/streak.py`: `streak(db, member)` -> `(current_weeks, best_weeks)` según la suposición 6 (una consulta de `started_at` y una de objetivos del miembro, agrupación por lunes local en Python) y `active_days(db, member, start, end)`. `app/progress/service.py` gana `training_progress(db, member)` que compone `week_progress`, `active_days`, `target.read` y `streak`; `week_progress` no se toca. Esquemas `Streak`, `TrainingProgress` y ruta `GET /progress/training`.

## Phase trp_tests

`tests/test_trp.py`, classname `tests.test_trp`, con `member_client`, `fake_clock` (miércoles 2026-01-14 12:00 UTC; Madrid UTC+1) y un helper que inserta sesiones terminadas directamente en la base (`engine`) en una fecha local. Un test por caso con el nombre exacto:
- TRP-001 `test_the_target_is_3_by_default`: `GET /training/target` da `{sessions_per_week: 3, next: null}`.
- TRP-002 `test_a_new_target_applies_from_the_next_monday`: PUT 4 y luego PUT 5 a mitad de semana dan 200 con actual 3 y `next` = 5 desde `2026-01-19`; al avanzar el reloj al lunes 19 el objetivo actual es 5 y `next` es `null`; además un PUT al valor vigente limpia el pendiente.
- TRP-003 `test_an_invalid_target_is_rejected`: 0, 15, 2.5, `4.0`, sin valor, texto y booleano dan 422 `invalid_target` y el objetivo no cambia; además 401 sin sesión.
- TRP-004 `test_past_weeks_keep_the_target_they_had`: tres semanas con 3 sesiones con el objetivo por defecto, cambio a 4 efectivo desde el lunes siguiente; tras él `streak.current_weeks == 3`, y una semana con 3 sesiones bajo el 4 no cumple.
- TRP-005 `test_the_streak_counts_consecutive_met_weeks`: semanas completas de 3, 4 y 3 sesiones y la actual con 1: racha 3, mejor 3, `sessions` 1 y `target.sessions_per_week` 3.
- TRP-006 `test_the_current_week_never_counts`: igual con 3 sesiones en la semana actual; la racha sigue en 3.
- TRP-007 `test_a_missed_week_resets_the_streak`: semanas de 3, 3, 2 y 3: actual 1 y mejor 2.
- TRP-008 `test_deleting_a_session_recomputes_the_streak`: racha 3; `DELETE /sessions/{id}` de una sesión de la semana más antigua; la lectura siguiente da actual 2 y mejor 2.
- TRP-009 `test_a_timezone_change_recomputes_the_streak`: tres sesiones de una semana, una el domingo 23:30 Madrid; con Madrid la semana cumple 3; al cambiar a Europe/Helsinki esa sesión pasa a la semana siguiente, la primera tiene dos y no cumple, y la racha se recalcula.
Además tests auxiliares no enlazados: `active_days`, 401 en `GET /progress/training`, y que `GET /progress/week` sigue sin `target` ni `streak`. `tests/test_progress_openapi.py` afirma las rutas nuevas, `requestBody.required` del PUT y los códigos 200/422.
