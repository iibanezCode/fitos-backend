# T02 · Semilla demo con meta de peso (fitos-backend)

## Auditoría y base

Plan de T02 de `nature-overhaul` sobre `fitos-backend` `develop` en `1908cd4` (incluye la integración de T01 en `60e92a0` y el arreglo de `contracts.lock` de `exercises-api` en `1908cd4`, por lo que el test del lock pasa), con la propose congelada en `fitos-docs` `391c56d`. Dependencia: T01 (`ea3d211`, probado en `8e1831f`), que añadió el modelo `BodyGoal` (tabla `body_goals`, una fila por miembro con índice único, `weight_kg`, `start_kg`, `set_on`, `created_at`, `updated_at`), las rutas `PUT/DELETE /body/goal`, `goal` en `GET /progress/body` y el borrado de `BodyGoal` en `seed_demo.reset`. Contrato `progress-api` en `d6e23f338abd58537958ccd7894082d8f334e851` (sha256 `496c91eb…7b394`), sección «Weight goal (nature-overhaul)»; T02 no cambia el contrato ni su copia. Caso: DEM-013 (nuevo) y el requisito modificado DEM-R03 («a weight goal below the latest weight whose start is the first seeded weight»).

Código leído: `app/seed_demo.py` (`seed`, `seed_progress` con `MEASUREMENT_OFFSETS = range(-82, 1, 2)`, `WEIGHT_START/END`, `WEIGHT_NOISE`, `reset`), `app/progress/goal.py` (`figures`, `view`), `app/progress/body.py` (`body_summary`: el peso actual es el último punto de `trend`, o `latest` sin `trend`), `app/models.py` (`BodyGoal`), `tests/test_dem.py` (`late`, `run_seed`, `dump`, `login`, `test_running_the_seed_twice_changes_nothing`, `test_reset_removes_only_the_demo_data`, `test_the_demo_member_has_measurements_and_a_streak`).

## Decisiones de alcance (congeladas; no se reabren)

D18: la semilla demo pone una meta cuya partida es el primer peso sembrado. DEM-013: una meta por debajo del último peso, con partida y fecha de la primera medida sembrada; el resumen la muestra no alcanzada, con kg restantes y un progreso entre 0 y 1; una segunda ejecución no cambia nada. La semilla escribe en la base directamente, así que puede fijar la partida en la primera medida aunque la API tome la más reciente (contrato: la partida es un valor guardado). Nombre del test exacto del punto congelado: `tests.test_dem::test_the_demo_member_has_a_weight_goal`, sin parametrizar.

## Decisiones locales de este plan

1. La meta se crea en `seed_progress`, justo después de las 42 medidas, a través del modelo `BodyGoal`: `weight_kg = GOAL_WEIGHT` (constante nueva `Decimal('77.0')`), `start_kg` = peso ya cuantizado de la primera medida sembrada (índice 0, offset −82), `set_on` = fecha de esa medida (`today − 82 días`). `created_at`/`updated_at` toman el valor por defecto `clock.now`. El docstring de `seed_progress` menciona la meta.
2. Cifras esperadas con los datos deterministas actuales (no cambian las medidas): primer peso 84.0 + 0.3 = 84.3; último peso (hoy) 79.5 − 0.2 = 79.3; los cuatro pesos de la ventana de 7 días que acaba hoy son 79.7, 80.0, 79.9 y 79.3, así que el último punto de `trend` es 79.7. Con meta 77.0: pérdida (77.0 < 84.3), no alcanzada (79.7 > 77.0), `remaining_kg` 2.7, `progress` (84.3 − 79.7)/(84.3 − 77.0) = 0.630 → 0.63. 77.0 está por debajo del último peso (79.3) con margen y por debajo de cualquier peso sembrado, de modo que la meta sigue sin alcanzarse con el ruido fijo.
3. Idempotencia: `seed` ya devuelve `False` sin escribir si el miembro demo existe, así que la segunda ejecución no crea otra meta ni toca la existente (y el índice único de `body_goals` impediría una segunda fila). `--reset` ya borra las metas demo (T01). No se cambia `reset`.
4. Nada de textos nuevos visibles (la meta no tiene nota), así que DEM-R03 en español no se ve afectado.

## Impacto y regresión

- Solo `app/seed_demo.py` y `tests/test_dem.py`. Sin migraciones, sin cambios de esquema ni de rutas, sin datos existentes transformados: la semilla solo escribe filas para un miembro demo nuevo (`changes_data: false`, como en las tareas de semilla anteriores, demo-seed T02 y 07 T07).
- `test_reset_removes_only_the_demo_data` gana la aserción de que el miembro demo resembrado tiene exactamente una meta (y el miembro normal conserva la suya, ya comprobado por `snapshot`).
- Los demás tests de `test_dem.py` (medidas y racha DEM-010, ejecución doble DEM-007, reset DEM-008, cardio DEM-011/012) siguen sin cambios: las medidas, sesiones y objetivos no cambian. `test_running_the_seed_twice_changes_nothing` compara el volcado completo de todas las tablas, incluida `body_goals`.
- Regresión: se ejecuta la suite completa `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`); explícitamente DEM-013, DEM-007, DEM-008, DEM-010 y DEM-R03, más `tests/test_bdy_goal.py` y `tests/test_bdy.py`, que no cambian.

## Phase seed_goal

Objetivo: el miembro demo tiene una meta de peso cuya partida y fecha son las de la primera medida sembrada, por debajo del último peso y no alcanzada.

Cambios en `app/seed_demo.py`:
- Constante `GOAL_WEIGHT = Decimal('77.0')` junto a `WEIGHT_START, WEIGHT_END`.
- En `seed_progress`, guardar la primera `BodyMeasurement` creada y, tras el bucle, `db.add(BodyGoal(member_id=member.id, weight_kg=GOAL_WEIGHT, start_kg=first.weight_kg, set_on=first.date))` antes del `flush`. `BodyGoal` ya está importado (T01 lo usa en `reset`).

Test nuevo en `tests/test_dem.py`, `test_the_demo_member_has_a_weight_goal(engine, seeded, fake_clock, client, allow)` (contribución de la tarea a DEM-013):
- Dado una base vacía (fixtures `engine`/`seeded`, solo el catálogo) y `today = late(fake_clock)`, ejecuta la semilla (`run_seed(engine) == 0`) e inicia sesión como el miembro demo.
- Lee `GET /api/measurements` y toma la medida de fecha más antigua; lee `GET /api/progress/body`.
- Comprueba: `goal` no es `null`; `goal['start_kg']` es el peso de la primera medida y `goal['set_on']` su fecha (`today − 82 días`); `goal['weight_kg'] < body['latest']['weight_kg']` (por debajo del último peso) y `< start_kg` (una pérdida); `reached is False`; `remaining_kg > 0` e igual a `|actual − meta|` redondeado a un decimal, con `actual` el último punto de `trend`; `0 < progress < 1`. Además los valores esperados concretos de la decisión local 2 (`start_kg` 84.3, `weight_kg` 77.0, `remaining_kg` 2.7, `progress` 0.63).
- En base: exactamente una fila `BodyGoal` del miembro demo.
- Segunda ejecución: `run_seed(engine) == 0`, el volcado `dump(engine)` es idéntico al anterior y el `goal` del resumen es el mismo.

Ajuste en `test_reset_removes_only_the_demo_data`: tras `--reset`, el miembro demo nuevo tiene exactamente una `BodyGoal`.

Tests: `tests/test_dem.py` (todos), `tests/test_bdy_goal.py` y `tests/test_bdy.py` como regresión del cálculo de la meta y del resumen.
