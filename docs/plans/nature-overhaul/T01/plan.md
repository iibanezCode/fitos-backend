# T01 · Meta de peso: modelo, rutas y la meta en el resumen corporal (fitos-backend)

## Auditoría y base

Plan de T01 de `nature-overhaul` sobre `fitos-backend` `develop` en `f8e3396` (cabeza de migraciones `0021_cardio`), con la propose congelada en `fitos-docs` `391c56d`. Contrato `progress-api` pinchado en `d6e23f338abd58537958ccd7894082d8f334e851` (sha256 `496c91eb5472e474aa1903c5a6cd68c1440b7e30a8e4f2dc8d28df2a89e7b394`), sección «Weight goal (nature-overhaul)». Casos: BDY-018 a BDY-022 del requisito BDY-R04 (BDY-018 y BDY-021 son puntos de contrato compartidos con fitos-web; aquí solo los tests de productor). Sin dependencias. T02 (meta del miembro demo, DEM-013) depende de esta tarea; aquí no se siembra ninguna meta.

Código leído: `app/models.py` (`BodyMeasurement`, `WeeklySessionTarget`: `Uuid`, `Numeric(4,1)`, índices únicos, `clock.now`), `app/progress/{body,measurements,router,schemas,target}.py` (`raw_body`, `_number` con 20.0–500.0 y un decimal, `local_today`, `body_summary` con `latest` y `trend`), `app/errors.py` (`ApiError(status, code, **extra)` da `{error: {code, ...}}`), `app/security/csrf.py`, `app/seed_demo.py` (`reset` y su regla de cubrir toda tabla con `member_id`), `alembic/env.py` (una transacción por ejecución), `alembic/versions/0013_weekly_session_target.py` y `0021_cardio.py`, `tests/test_bdy.py`, `tests/test_migrations.py`, `tests/test_car.py`, `tests/test_exc.py`, `tests/test_dem.py`, `tests/test_progress_openapi.py`, `tests/test_auth_contract.py`, `contracts.lock`.

## Decisiones de alcance (congeladas; no se reabren)

D10: una meta opcional sin historial, solo con al menos una medida; la partida es el peso más reciente y se conserva al cambiar la meta; el servidor calcula lo que falta, el progreso y si se ha alcanzado; sin proyecciones, predicciones ni bandas. D21: la meta es dato del miembro (exportación de la propose 15 y borrado con los datos del miembro), como CAR-R06 para el cardio. Nombres de test exactos de los puntos congelados (`tests.test_bdy_goal`), sin parametrizar los tests enlazados.

## Suposiciones de este plan (a confirmar en la revisión)

1. Almacenamiento: tabla nueva `body_goals` (no columnas en `members`), una fila por miembro con índice único sobre `member_id`. Guarda `weight_kg`, `start_kg` y `set_on`; nada más. Borrar la meta borra la fila; no hay historial.
2. `start_kg` y `set_on` son el peso y la fecha de la medida más reciente por fecha de todas las del miembro (no solo la ventana de 90 días), leída en el momento de crear la meta. `set_on` es la fecha de esa medida (BDY-018: medida del 14 de septiembre, `set_on` 14 de septiembre aunque hoy sea otro día), no la fecha de hoy.
3. `PUT /body/goal`:
   - Validación manual con `raw_body` y la misma función `_number` de las medidas (20.0–500.0, un decimal comparando el valor, `range` antes que `decimals`, booleano o texto es `range`, entero válido). Ausente o `null` es `required`; JSON inválido o un cuerpo que no es objeto también es `required`. Error: `422 invalid_goal {fields: [{field: 'weight_kg', code}]}`.
   - Precedencia: 401/403 (sesión, CSRF) → 422 → 409. Un miembro sin medidas con un valor inválido recibe 422.
   - `409 no_measurements` si el miembro no tiene ninguna medida, también al cambiar una meta existente (el contrato dice «when the member has no measurement»); la meta existente no cambia.
   - Si ya hay meta: solo cambia `weight_kg` (y `updated_at`); `start_kg` y `set_on` se conservan aunque se editen o borren medidas. Si no hay: se crea con la partida de la suposición 2. Respuesta `200 {weight_kg, start_kg, set_on}`.
   - Nada se guarda en un fallo: la validación y la comprobación de medidas ocurren antes de cualquier escritura.
   - Carrera de dos `PUT` de creación simultáneos: el índice único produce `IntegrityError`; se hace rollback, se relee la meta y se aplica como cambio (conserva la partida de la primera).
   - Una meta igual a la partida se admite.
4. `DELETE /body/goal`: borra la fila del miembro si existe y responde `204` siempre, sin cuerpo.
5. Ningún miembro alcanza la meta de otro: las rutas no llevan id; todo se filtra por `member.id` de la sesión.
6. `goal` en `GET /progress/body`: `null` sin meta; si no, `{weight_kg, start_kg, set_on, remaining_kg, progress, reached}` calculado con `Decimal`:
   - Peso actual: último valor de `trend` (ya redondeado a un decimal, el que ve el cliente) o, si `trend` es `null`, `latest.weight_kg`. Sin ninguna medida: `remaining_kg` y `progress` `null`, `reached` `false` (esta regla va antes que la de meta igual a la partida).
   - Pérdida si `weight_kg < start_kg`, ganancia si es mayor. `reached`: actual ≤ meta en pérdida, ≥ meta en ganancia, y siempre si `weight_kg == start_kg`.
   - `remaining_kg`: `|actual − meta|` redondeado a un decimal (ROUND_HALF_UP), `0` si se ha alcanzado.
   - `progress`: `(start − actual) / (start − meta)` acotado a 0–1 y redondeado a dos decimales (ROUND_HALF_UP), `1` si se ha alcanzado. Si el peso se aleja de la meta, `0`. Puede redondear a `1.0` sin estar alcanzada cuando falta muy poco respecto a una distancia muy grande; se sigue la regla del contrato tal cual.
   - Comprobaciones BDY-022: (81.9 − 79.3)/(81.9 − 77.0) = 0.5306 → 0.53 y faltan 2.3; ganancia (64.0 − 66.0)/(64.0 − 70.0) = 0.333 → 0.33 y faltan 4.0.
   - Serialización como número JSON (float) y `set_on` como `YYYY-MM-DD`. El resto de campos del resumen no cambia.
7. Migración `0022_body_goal` (`down_revision = '0021_cardio'`). El downgrade rechaza con `RuntimeError` si hay metas (como `0021_cardio` con sus datos) para no perder datos del miembro en silencio; sin metas borra índice y tabla.
8. D21: la propose 15 (exportación y borrado de cuenta) no existe aún en el código; la meta queda ligada a `member_id` para que la incluya. La única rutina de borrado de datos de miembros que existe hoy es `seed_demo.reset`, y su regla (comprobada por `tests/test_dem.py::test_reset_covers_every_table_with_a_member_id`) exige añadir `delete(BodyGoal)`; se añade antes de borrar `Member`. No se añade ninguna exportación.
9. OpenAPI: `PUT /api/body/goal` con `requestBody` requerido (`weight_kg` número) y respuestas 200/409/422; `DELETE /api/body/goal` con 204; el esquema `BodyProgress` gana `goal` (nullable) con el esquema `BodyGoalSummary`.

## Impacto y dependencias

- Rutas nuevas bajo el router de progreso (`/api` con dependencia CSRF): `PUT` y `DELETE /api/body/goal`.
- `GET /progress/body` gana la clave `goal`; el resto de su salida no cambia (BDY-R02). Ningún consumidor del backend usa `body_summary` además de la ruta (las herramientas de lectura de la IA no leen medidas).
- Nueva cabeza de migraciones `0022_body_goal`: las aserciones `get_heads() == ['0021_cardio']` de `tests/test_migrations.py`, `tests/test_car.py` y `tests/test_exc.py` pasan a `['0022_body_goal']`; las de `down_revision` de revisiones anteriores no cambian.
- `tests/test_car.py::test_the_migration_can_be_downgraded_and_upgraded_again` comprueba el rechazo del downgrade de `0021_cardio` desde la cabeza. `alembic/env.py` ejecuta todos los pasos en una transacción y en SQLite el DDL de 0022 podría no deshacerse al fallar 0021; para que el test siga probando solo la guarda de 0021 de forma determinista se baja antes a `0021_cardio` (sin metas, siempre posible) y luego se intenta `0020_reports`; las aserciones de versión `0021_cardio` se mantienen.
- `tests/test_dem.py::populate` añade una meta a cada miembro poblado para que `test_reset_removes_only_the_demo_data` compruebe que el reset borra la meta demo y conserva la del miembro normal.
- fitos-web consume el contrato en sus tareas; T02 de backend siembra la meta demo.

## Regresión y verificación

Se ejecuta la suite completa `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`). Regresión explícita: BDY-018 a BDY-022 y BDY-R02 (los tests de `tests/test_bdy.py` del resumen corporal siguen pasando sin cambios). Datos existentes: los dos tests de migración parten de una base en `0021_cardio` con miembro, sesión, rutina y medidas previas. Antes de enviar, comprobación adicional (no enlazada como evidencia) del ciclo upgrade/downgrade/upgrade de `0022_body_goal` contra un PostgreSQL efímero si está disponible (no contra el stack Docker en marcha).

## Phase schema

Objetivo: persistencia de la meta y su migración con datos existentes.

- `app/models.py`: modelo `BodyGoal` (`__tablename__ = 'body_goals'`) con `id`, `member_id` (FK `members.id`, NOT NULL), `weight_kg` y `start_kg` `Numeric(4, 1)`, `set_on` `Date`, `created_at` y `updated_at` con `clock.now` (`onupdate`), y `Index('uq_body_goals_member_id', 'member_id', unique=True)`.
- `alembic/versions/0022_body_goal.py`: docstring, `revision = '0022_body_goal'`, `down_revision = '0021_cardio'`; `upgrade` crea tabla e índice único; `downgrade` cuenta filas de `body_goals` y lanza `RuntimeError('Cannot downgrade 0022_body_goal: N weight goal(s) exist; delete them first.')` si hay alguna, si no borra índice y tabla.
- `app/seed_demo.py`: importar `BodyGoal` y añadir `delete(BodyGoal).where(BodyGoal.member_id.in_(ids))` en `reset` junto a `BodyMeasurement` (antes de `Member`).
- `tests/test_migrations.py`:
  - `test_body_goal_migration_keeps_existing_data`: base `catalog_database`, upgrade a `0021_cardio`, inserta una rutina y dos medidas del miembro existente; guarda `members`, `sessions`, `routines` y `body_measurements`; comprueba que no existe `body_goals`; upgrade a `head`; cabeza única `['0022_body_goal']` con `down_revision` `0021_cardio`; la tabla existe, vacía, con columnas `{id, member_id, weight_kg, start_kg, set_on, created_at, updated_at}` y el índice único; las filas previas son idénticas; se puede insertar una meta para el miembro y una segunda para el mismo miembro viola la unicidad.
  - `test_body_goal_migration_downgrade_and_upgrade`: base en `head` con datos existentes y una meta; el downgrade a `0021_cardio` lanza `RuntimeError` con «1 weight goal(s)», la versión sigue en `0022_body_goal` y la meta y las medidas siguen; tras borrar la meta, el downgrade quita la tabla y conserva las demás filas; un nuevo upgrade a `head` la recrea vacía con las filas previas intactas.
  - Las aserciones de cabeza `0021_cardio` existentes pasan a `0022_body_goal`.
- `tests/test_car.py`: cabeza a `0022_body_goal`; en el test de downgrade, bajar a `0021_cardio` antes de cada intento rechazado hacia `0020_reports` (ver Impacto); el downgrade limpio a `0020_reports` sin datos de cardio no cambia.
- `tests/test_exc.py`: cabeza a `0022_body_goal`.
- `tests/test_dem.py`: importar `BodyGoal`; `populate` añade `BodyGoal(member_id=member.id, weight_kg=75.0, start_kg=80.0, set_on=2026-01-01)` a las filas devueltas.

## Phase goal_api

Objetivo: las rutas de la meta y la meta calculada en el resumen corporal.

- `app/progress/goal.py` (nuevo): `parse(raw)` → `Decimal` o lanza `422 invalid_goal`; `latest_measurement(db, member)` (orden por fecha descendente, una fila); `read(db, member)`; `put(db, member, raw)` (valida, 409 sin medidas, cambia o crea con la partida, rollback y reintento como cambio ante `IntegrityError`); `remove(db, member)`; `view(goal)` → `{weight_kg, start_kg, set_on}`; `figures(goal, current)` → añade `remaining_kg`, `progress`, `reached` con las reglas de la suposición 6.
- `app/progress/body.py`: `body_summary` calcula el peso actual (último punto de `trend` como `Decimal(str(...))` o el peso de `latest_row`, o `None`) y añade `'goal': None` o `goal.figures(...)`.
- `app/progress/schemas.py`: `Goal {weight_kg: float, start_kg: float, set_on: date}`, `BodyGoalSummary(Goal)` con `remaining_kg: float | None`, `progress: float | None`, `reached: bool`; `BodyProgress.goal: BodyGoalSummary | None`.
- `app/progress/router.py`: `GOAL_BODY` para `openapi_extra`; `@router.put('/body/goal', response_model=Goal, responses={409: no_measurements, 422: invalid_goal})` con `raw=Depends(raw_body)`; `@router.delete('/body/goal', status_code=204)` que devuelve `Response(status_code=204)`.
- `tests/test_bdy_goal.py` (nuevo; reloj fijo con `fake_clock`, ayudantes propios para medidas y segundos miembros, sin parametrizar):
  - `test_a_goal_is_set_with_the_latest_weight_as_its_start` (BDY-018): hoy 20 de septiembre de 2026; se guarda primero 81.9 kg el 14 de septiembre y después 82.4 kg el 10 de septiembre (para probar que cuenta la fecha, no el orden de alta); `PUT` 77.0 → 200 `{weight_kg: 77.0, start_kg: 81.9, set_on: '2026-09-14'}`; el resumen devuelve esa meta con `remaining_kg` 4.9, `progress` 0.0 y `reached` false (sin tendencia, actual 81.9); otro miembro con medidas lee `goal: null`.
  - `test_an_invalid_goal_is_rejected` (BDY-019): miembro con medidas envía `{}`, 19.9, 500.1 y 77.25 → 422 `invalid_goal` con `[{field: 'weight_kg', code}]` `required`, `range`, `range`, `decimals`; un miembro sin medidas envía 77.0 → 409 `{error: {code: 'no_measurements'}}`; ambos resúmenes siguen con `goal: null` y no hay filas en `body_goals`.
  - `test_changing_the_goal_keeps_its_start` (BDY-020): meta 77.0 con partida 81.9 (fecha d1), medida posterior 79.3 (fecha d2); cambiar a 75.0 → partida 81.9/d1; editar la medida de 81.9 a 82.0 → `GET` sigue con partida 81.9/d1; borrar la meta y fijar 76.0 → partida 79.3/d2.
  - `test_a_goal_can_be_removed` (BDY-021): un miembro con meta y otro sin ella hacen `DELETE` → 204 ambos y el resumen tiene `goal: null`.
  - `test_the_server_computes_what_remains_for_a_loss_and_a_gain` (BDY-022): cuatro miembros: pérdida 77.0 desde 81.9 con tres medidas recientes de media 79.3 → 2.3, 0.53, false; pérdida 77.0 desde 81.9 con media 76.8 → 0, 1, true; ganancia 70.0 desde 64.0 con solo dos medidas y última 66.0 (tendencia `null`) → 4.0, 0.33, false; meta igual a la partida 80.0 con una medida posterior distinta → `reached` true.
  - Tests adicionales no enlazados: meta sin ninguna medida tras borrarlas todas (`remaining_kg` y `progress` `null`, `reached` false, partida intacta); progreso acotado a 0 cuando el peso se aleja; un `PUT` inválido con meta existente no la cambia; un miembro con meta y sin medidas recibe 409 al cambiarla y la meta no cambia; las rutas piden sesión (401) y CSRF.
- `tests/test_progress_openapi.py`: `test_openapi_describes_the_goal_routes` comprueba `put`/`delete` de `/api/body/goal`, sus códigos, `requestBody` requerido y que `BodyProgress` tiene `goal`.

## Phase contract

Objetivo: el productor fija la revisión congelada del contrato.

- `contracts/progress-api.md`: copia byte a byte de `fitos-docs` `d6e23f338abd58537958ccd7894082d8f334e851:contracts/progress-api.md` (sha256 `496c91eb…7b394`, comprobado).
- `contracts.lock`: la entrada `progress-api.md` pasa a esa revisión y ese sha256.
- `tests/test_auth_contract.py::test_contract_copies_match_the_lock` lo verifica; no cambia.
