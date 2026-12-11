# T06 · Cardio en objetivo, racha y días activos, récords intactos y ruta de cardio de Progreso (fitos-backend)

## Auditoría y base

Plan de T06 de `07-manual-cardio` sobre `fitos-backend` `develop` con T01 a T05 integradas (cabeza de migración `0021_cardio`; sin migración nueva). Casos (8): TRP-022 a TRP-027 (requisito TRP-R06) y TRP-030, TRP-031 (TRP-R07). Contrato fijado: `progress-api` 3d1b7c3 (punto de contrato en TRP-030; el helper sincroniza `contracts/progress-api.md` y `contracts.lock` al implementar, sin edición manual; se repinean los tests que fijen la revisión anterior e9a8205, si los hay). Decisiones leídas: D07, D08, D11, D13, D15, D20, D22, D26, D28 y las notas N-02 y N-04.

Código leído: `app/progress/{service,streak,target,records,router,schemas}.py`, `app/history/service.py` (`visible`, `rounded`), `app/workouts/cardio.py` (`cardio_figures`, `entries_detail`), `app/workouts/service.py` (cierre de borrador, `new_records`), `app/models.py` (`WorkoutSession.kind`, `WorkoutCardioEntry`), `tests/test_trp.py`, `tests/test_his.py` (`add_cardio`), `tests/test_car.py` (`cardio_client`, `post`, `entry`), `tests/test_progress_openapi.py`.

Estado actual comprobado en el código: `week_progress`, `streak.local_days`, `streak.streak` y `streak.active_days` leen sesiones terminadas no borradas sin mirar el tipo, así que cardio ya cuenta en semana, objetivo, racha y días activos; `week_progress` suma volumen solo de series completadas (cardio no tiene). `set_rows` lee `WorkoutSessionSet`, por lo que récords, mejor sesión, `new_records` y `exercise_list` no ven el cardio. Cambios de código necesarios: (a) `exercise_progression` debe dar 404 para un ejercicio de cardio (hoy da 200 con puntos vacíos); (b) `weekly_volume` cuenta las sesiones de cardio en `sessions` y D20 pide solo fuerza; (c) la ruta nueva `GET /progress/cardio`.

Sin datos persistidos nuevos: `changes_data: false` en las tres fases. El dato existente se ejercita en los mismos tests mixtos (sesiones de fuerza con series junto a cardio) y en la suite completa.

## Decisiones locales de este plan

1. Nuevo módulo `app/progress/cardio.py` con `cardio_progress(db, member)`. Reutiliza `window_start` y `local_date` de `records.py`/`streak.py` (12 semanas lunes a domingo en la zona del miembro, ascendentes, la actual incluida). Lee sesiones `kind == 'cardio'` terminadas y no borradas (`visible()`), asigna cada una a la semana de su `started_at` local y suma las entradas con una consulta en lote (`WorkoutCardioEntry`): `duration_s` es la suma de duraciones de las entradas (entero, `null` si no hay sesión de cardio en la semana), `distance_km` la suma de las distancias existentes con `Decimal` redondeada a 2 decimales (`rounded`), `null` si ninguna entrada tiene distancia; nunca cero. Los totales son las mismas sumas sobre las 12 semanas con las mismas reglas de `null`. Sin ritmo (contrato). Una sesión de cardio sin entradas (no debería existir) cuenta como sesión con duración 0 sin 500; es un caso límite sin figura de contrato y no se cubre con caso propio.
2. Esquemas `CardioWeek` y `CardioProgress` en `app/progress/schemas.py`; ruta en `router.py` con `current_member` (401 sin sesión, como el resto) y respuesta `200` descrita en OpenAPI; `tests/test_progress_openapi.py` gana una aserción de la ruta.
3. `weekly_volume`: la consulta de sesiones filtra `WorkoutSession.kind == 'strength'`; los volúmenes ya salen solo de series. Una semana solo de cardio queda con 0 sesiones y 0 kg, sin cambio de forma ni de campos. `GET /progress/week` y `/progress/training` no cambian (siguen contando ambos tipos, D20).
4. `exercise_progression`: tras cargar el ejercicio, si `exercise.kind == 'cardio'` se responde `ApiError(404, 'not_found')`, igual que un ejercicio desconocido. `exercise_list` ya solo lista ejercicios con series completadas, de modo que no necesita cambio; el test lo confirma.
5. TRP-025: no hay ruta de «última vez» para cardio que tocar (T05: sin «última vez»). El resumen de cierre de una sesión de cardio (`POST /sessions/cardio`) no lleva `new_records` por contrato de `session-api`; el test lo aserta.
6. Pruebas: un caso, un test, sin parametrizar (D26); clase `tests.test_trp`, nombre `test_<título en snake_case>`. Se reutilizan `lifted`, `sessions`, `week_monday`, `catalog` de `tests/test_trp.py` y `add_cardio`/`email_of` de `tests/test_his.py`; el reloj de `test_trp.py` es el miércoles 14 ene 2026 (los casos que piden viernes lo fijan con `fake_clock`).
7. Ejecución: el worktree no tiene `python` en el PATH; se usa el shim/venv de T03 a T05 con `PYTHONPATH` al worktree. La suite completa debe pasar; el recuento se toma del JUnit real.
8. Huecos fuera de alcance, no bloqueantes: `app/ai/read_tools.py` `workout_summary` muestra 0 series y 0 volumen en cardio (ya registrado en T04, D11). Cualquier otro hueco que se descubra se registra con `workflow.py finding` en T06 antes de integrar.

## Impacto y regresión

Toca `app/progress/{records,cardio,router,schemas}.py`, `tests/test_trp.py`, `tests/test_progress_openapi.py` y los ficheros de contrato sincronizados por el helper. Riesgo: cambiar `weekly_volume` altera `sessions` de semanas con cardio, que ningún test existente de fuerza cubre con cardio; los tests de fuerza existentes mantienen sus cifras. Regresión: los 8 casos más la suite `default` completa.

## Phase week_streak

Casos TRP-022, TRP-023 y TRP-024 (decisión 6). Sin cambio de código esperado: los tests confirman el comportamiento existente; si alguno falla, se corrige el código en `app/progress/streak.py` o `service.py` dentro de esta fase.

- TRP-022 `test_cardio_sessions_reach_the_weekly_target`: semana completa anterior con objetivo 3 por defecto, una sesión de fuerza y dos de cardio (`add_cardio`); `GET /progress/training` da racha actual 1 y mejor 1.
- TRP-023 `test_deleting_a_cardio_session_recomputes_the_streak`: la misma semana; se borra una de cardio con `DELETE /sessions/{id}` y la racha pasa a 0 y 0.
- TRP-024 `test_cardio_days_are_active_days`: viernes, esta semana: fuerza y cardio el lunes y cardio el miércoles; `sessions` 3, `active_days` 2 y `volume_kg` solo de la de fuerza.

## Phase strength_only

Casos TRP-025, TRP-026 y TRP-027 (decisiones 3 a 5).

- TRP-025 `test_cardio_makes_no_records_and_no_progression`: Press banca 80 kg x 5 de fuerza y una sesión de cardio con Correr; `GET /progress/records` solo trae Press banca y la mejor sesión es la de fuerza; `GET /progress/exercises/{Correr}` da 404; otra sesión de cardio por `POST /sessions/cardio` da 201 con el resumen sin `new_records`.
- TRP-026 `test_the_exercise_selector_lists_only_strength_exercises`: series completadas de Press banca y entradas de Correr en las últimas 12 semanas; `GET /progress/exercises` lista Press banca y no Correr; la progresión de Correr da 404 y la de Press banca sigue siendo 200.
- TRP-027 `test_the_weekly_volume_does_not_switch_for_a_cardio_week`: 12 semanas con ocho solo de cardio y cuatro de fuerza con volumen; `GET /progress/volume` da doce semanas, las de solo cardio con 0 sesiones y 0 kg, las de fuerza con sus cifras y las claves de cada semana siguen siendo `week_start`, `sessions` y `volume_kg`.

## Phase cardio_route

Casos TRP-030 y TRP-031 (decisiones 1 y 2). Punto de contrato de `progress-api` en TRP-030.

- TRP-030 `test_the_cardio_figures_cover_twelve_weeks`: una semana con dos sesiones (1800 s con 5 km y 1800 s con 3 km), otra con una de 2700 s sin distancia y el resto sin cardio; `GET /progress/cardio` da doce semanas ascendentes, la primera con 2 sesiones, 3600 s y 8.0 km, la segunda con 1, 2700 s y distancia nula, las demás con 0 y nulos, y totales 3 sesiones, 6300 s y 8.0 km.
- TRP-031 `test_without_cardio_the_figures_are_missing_and_not_zero`: miembro con solo sesiones de fuerza; doce semanas con 0 sesiones y `duration_s`/`distance_km` nulos, y totales 0 con nulos. Se aserta también 401 sin sesión.
