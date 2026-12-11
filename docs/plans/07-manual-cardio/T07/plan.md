# T07 · Seed demo con cardio y reset de todas las tablas con miembro (fitos-backend)

## Auditoría y base

Plan de T07 de `07-manual-cardio` sobre `fitos-backend` `develop` con T01 a T06 integradas (cabeza de migración `0021_cardio`; sin migración nueva). Casos (3): DEM-005 (modificado, requisito DEM-R03), DEM-011 (nuevo, DEM-R03) y DEM-012 (nuevo, DEM-R04). Sin contrato vendorizado. Decisiones leídas: D10, D23, D25, D26 y D27.

Código leído: `app/seed_demo.py` (`seed`, `seed_history`, `reset`), `app/models.py` (`WorkoutSession.kind`, `WorkoutCardioEntry` sin `member_id`, `Routine`, `RoutineExercise`), `app/workouts/cardio.py` (`log_by_hand`), `app/workouts/service.py` (`default_name`), `app/catalog/seed.py` (slugs `running`, `walking`, `cycling`, `elliptical`), `tests/test_dem.py` (`populate`, `late`, `test_reset_covers_every_table_with_a_member_id`).

Estado comprobado: el reset borra `WorkoutSessionSet`, `WorkoutSessionExercise` y `WorkoutSession` pero no `WorkoutCardioEntry` (la tabla cuelga de `workout_sessions` y no tiene `member_id`, así que el test de cobertura actual no la ve). Con las sesiones de cardio sembradas, el reset fallaría con clave foránea en motores que la apliquen (Postgres) o dejaría huérfanas en SQLite. Los routine items de cardio (objetivos de duración/distancia) ya cuelgan de `RoutineExercise`, que el reset borra.

Sin migración ni transformación de datos existentes: el seed escribe filas demo con los modelos y el reset las borra. `changes_data: false` en ambas fases; los datos existentes se ejercitan en el test de reset repetido (el demo anterior con sesiones, entradas y rutinas de cardio se sustituye).

## Decisiones locales de este plan

1. Las sesiones se crean con `WorkoutSession(kind='cardio')` y `WorkoutCardioEntry` directamente, no con `log_by_hand`: ésta limita el inicio a 30 días (D15) y el seed llega a unos 48 días atrás. El nombre usa `default_name(member, started, 'Cardio')` del servicio de sesiones. Las horas se construyen con `local_at` en la zona del miembro.
2. Fechas (`seed_cardio(db, member, today)`, tras `seed_history`): martes de las 6 semanas completas anteriores (07:00), sábados de las 3 anteriores (10:00), martes de la semana actual solo si es anterior a `today` (07:00) y hoy a las 07:00 solo si la hora local de `clock.now()` es 07:15 o más tarde. El viernes 11 dic 2026 a las 12:00 son 6 + 3 + 1 + 1 = 11.
3. Datos por sesión, en una tabla `CARDIO_PLAN` de la cronología: Correr, Caminar y Bicicleta con distancia (0,01 a 1000 km, dos decimales), una Elíptica sin distancia, una sesión de dos entradas (Caminar de calentamiento y Correr) y algunas con pulsaciones medias y notas en español. Todo dentro de los límites de D12. Las nueve sesiones históricas contienen todas las variantes; la de la semana actual y la de hoy son fijas. La de hoy dura 14 minutos para que termine antes de `now` (07:15 como mínimo) y respete `finished_at <= now`.
4. Reloj: igual que el seed actual, la fecha de «hoy» es la local de `clock.now()`; sin parámetros nuevos. Un segundo seed el mismo día sigue sin hacer nada (`seed` sale si el miembro existe).
5. `reset`: `delete(WorkoutCardioEntry).where(session_id.in_(workouts))` justo antes de `delete(WorkoutSession)` y después de los borrados que dependen de entradas; los ejercicios propios se borran después, así que la clave foránea de la entrada al ejercicio se respeta.
6. Tests existentes que cambian: `populate` añade una sesión de cardio con su entrada y una rutina de cardio con su item (filas del miembro; entradas por la sesión); `test_the_demo_member_has_twelve_weeks_of_finished_sessions` filtra por `kind` de fuerza (el historial ahora incluye cardio; `progress/week` cuenta ambos tipos) y mantiene sus cifras de fuerza; `test_reset_removes_only_the_demo_data` cuenta las sesiones de fuerza y las de cardio por separado; `test_the_demo_member_has_measurements_and_a_streak` debe seguir igual (la racha no cambia con cardio por semanas ya completas por fuerza).
7. Pruebas: un caso, un test, sin parametrizar (D26); clase `tests.test_dem`, nombre `test_<título en snake_case>`. Ejecución con el shim/venv de las tareas previas (`python` ausente del PATH en el worktree); la suite completa debe pasar y el recuento se toma del JUnit real.

## Impacto y regresión

Toca `app/seed_demo.py` y `tests/test_dem.py`. Riesgo: el historial y `progress/week` del demo ahora incluyen cardio, lo que obliga a ajustar las aserciones de DEM-005, DEM-010 y de los tests del seed que cuentan sesiones; la racha de fuerza no cambia. Regresión: DEM-005, DEM-011, DEM-012 y la suite `default` completa.

## Phase seed_cardio

Casos DEM-005 y DEM-011 (decisiones 1 a 4 y 6).

- DEM-011 `test_the_demo_member_has_cardio_sessions_in_the_recent_weeks`: reloj fijo en el viernes 11 dic 2026 a las 12:00 en Europe/Madrid, seed y login. El historial (`GET /sessions`) trae 11 sesiones de cardio en los martes de las 6 semanas completas, los sábados de las 3, el martes 8 dic y hoy a las 07:00; aparecen Correr, Caminar y Bicicleta con distancia, una Elíptica sin distancia y una sesión con dos entradas; cada valor está en los límites; la lista de hoy muestra la de las 07:00; `GET /progress/cardio` cuenta una sesión en la semana actual; las sesiones de fuerza y la racha no cambian respecto al seed sin cardio.
- DEM-005 `test_the_demo_member_has_twelve_weeks_of_finished_sessions`: se actualiza para leer solo las de fuerza (36 + las de la semana actual antes de la fecha fija), con las mismas cifras de semanas, pesos crecientes y repetición idéntica con `--reset`; `progress/week` se compara con fuerza más cardio de la semana.

## Phase reset_cardio

Caso DEM-012 (decisiones 5 y 6).

- DEM-012 `test_reset_removes_the_cardio_data_of_the_demo_member_only`: con claves foráneas activadas (`PRAGMA foreign_keys=ON` en la conexión del test), un miembro ordinario y un demo con sesión de cardio, entrada y rutina de cardio (vía `populate`); se ejecuta `--reset` dos veces seguidas; las filas del demo anterior no existen, el demo nuevo tiene sus 11 sesiones de cardio y sus entradas, no queda ninguna entrada huérfana (sin sesión) y las filas del miembro ordinario son idénticas. Comprueba también que todo modelo con clave foránea a `workout_sessions` o `routines` aparece en un `delete(...)` del reset.
