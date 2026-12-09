# T02 · Registrar una receta (fitos-backend)

## Auditoría y base

Plan de la tarea T02 de `10bc-recipes-targets`, sobre `fitos-backend` `develop` con T01 integrada (`be3a4d4`, plan T01 implementado). Propose congelada en `fitos-docs`; contrato `nutrition-api` en `337f60cb16b590fdd7a644cfbc320054ed57c01e`, SHA-256 `c7374adbd2535a92c4f352697fe9d5ca531cf21388d3f9a3c72cf295b8ce6fa2`, ya copiado y fijado en `contracts.lock` por T01. T02 depende de T01 (recetas, `recipe_values`, borrado de receta). El alcance es REC-007 y REC-013 a REC-016. Se consultaron esos casos, sus puntos backend, `decisions.md` D05-D07 y D15, el contrato (`POST /nutrition/entries/recipe`, `DELETE /nutrition/recipes/{id}`) y el código de `app/nutrition` (`entries.py`, `calc.py`, `schemas.py`, `recipes.py`, `foods.py`, `day.py`), `app/models.py`, `alembic/versions/0006` y `0008` y las pruebas `test_migrations`, `test_nut_entries`, `test_rec_recipes`.

Hechos de la base: `NutritionEntry` ya guarda un snapshot (`basis`, `serving_size`, `base_*`) y `compute()` recalcula `kcal…fiber` como `quantity × serving_size / 100 × base`. `PATCH /entries/{id}` ya recalcula con `compute()` y solo rechaza las entradas `manual_quick`. `DELETE /foods/{id}` ya desvincula entradas con `update(...).values(food_id=None)`. `EntryOut` no tiene `recipe_id`. `delete_recipe` borra ingredientes y receta, pero las entradas aún no referencian recetas.

## Decisiones de alcance

D07 fija el modelo: una receta se registra por porciones (decimales) como entrada `source: manual`, `unit: serving`, con snapshot de los valores por porción y referencia a la receta; editar o borrar la receta nunca reescribe la entrada. D05: los valores por porción salen de `recipe_values` con los alimentos vigentes en el momento del registro. D15: los cinco tests se crean con el `classname` y `name` exactos de la propose.

Diseño del snapshot (reutiliza el mecanismo existente en lugar de un camino de cálculo nuevo): la entrada guarda `base_kcal…base_fiber` = valores por porción de la receta (cuatro decimales, `base_fiber` nulo si ningún ingrediente la aporta), `serving_size = 100`, `basis = NULL`, `unit = 'serving'` y `quantity` = porciones. Así `compute()` produce `base × quantity` y `PATCH /entries/{id}` (REC-016) recalcula desde el snapshot sin tocar la receta. `name` es el de la receta en ese momento. La nueva columna nullable `recipe_id` apunta a la receta de origen (la API la devuelve); `ON DELETE SET NULL` y, como en `foods.py`, la desvinculación explícita en el borrado de la receta mantienen el comportamiento también sin `PRAGMA foreign_keys`. `recipe_id` se añade a `EntryOut` como nulo para el resto de entradas; no hay otro cambio de contrato.

Fuera de alcance: registrar por peso (D07), AIA (D12), objetivos (T03). La parte web (T02 de `fitos-web`) consume este contrato.

## Impacto y dependencias

Una migración (`0009_entry_recipe`), el modelo, el endpoint `POST /api/nutrition/entries/recipe` en `entries.py`, `EntryOut`/`serialized` con `recipe_id`, y el borrado de receta. `day.py` lista la entrada bajo su etiqueta con el nombre de la receta sin cambios, porque ya agrupa por `meal_id` y serializa con `serialized()`. Las entradas de alimento y rápidas no cambian salvo el campo nulo `recipe_id`. Se actualizan los tests de migración existentes afectados por la columna nueva (`test_entries_migration_keeps_existing_rows`, que fija el conjunto exacto de índices y de tablas referenciadas por clave externa de `nutrition_entries`, y `test_ai_migration_preserves_existing_member_data` y `test_ai_migration_downgrade_and_upgrade`, que comparan `select * from nutrition_entries` y deben tolerar el `NULL` añadido de `recipe_id`). Se amplían `test_nut_openapi.py` y `test_nut_access.py`; los tests de entradas, día y las lecturas de IA (`read_tools.py`) no usan `recipe_id`.

`review_depends_on`: `schema` es independiente (solo columna e índice). `logging` usa la columna. `lifecycle` desvincula entradas por la columna y prueba el endpoint de `logging` (REC-014 registra antes de editar o borrar). `contract` describe y prueba la superficie de `logging` y `lifecycle`.

## Regresión y verificación

Suite `default` (`python -m pytest --junitxml=artifacts/backend-tests.xml`). Revisar `test_nut_entries`, `test_nut_day`, `test_nut_foods`, `test_nut_quick`, `test_nut_openapi`, `test_nut_access`, `test_migrations`, `test_rec_recipes` y `test_rec_values`: las entradas de alimento y rápidas siguen calculando igual, borrar un alimento sigue desvinculando entradas, `food_in_recipe` se mantiene (REC-012) y la edición de alimento sigue recalculando recetas (REC-011). Los cinco enlaces de `verification_parts` deben aparecer literalmente en JUnit y ejecutar el comportamiento.

## Phase schema

Migración `0009_entry_recipe` (revisión anterior `0008_recipes`): `nutrition_entries.recipe_id` `Uuid` nullable, clave externa a `nutrition_recipes.id` con `ondelete='SET NULL'` (mediante `batch_alter_table` para SQLite) e índice `ix_nutrition_entries_recipe_id`. Sin relleno: toda fila previa queda con `NULL`. `downgrade` quita índice y columna. El modelo `NutritionEntry` añade `recipe_id`.

Estado anterior: existen entradas de alimento (con snapshot), rápidas e históricas y recetas de T01. Test con datos existentes, enlazado en `test_links`: `tests.test_migrations::test_recipe_entry_migration_preserves_existing_entries` parte de `ai_database` (head `0006` con la entrada «Avena» sembrada), sube a `head`, comprueba que la columna y el índice existen, que las filas previas de `members`, `nutrition_foods`, `nutrition_meals` y `nutrition_entries` son idénticas salvo la columna nueva (`NULL`), y que tras bajar a `0008_recipes` y volver a subir los datos permanecen. Los tres tests existentes citados arriba se ajustan en esta fase. Es un test nuevo con nombre propio, distinto de los nombres de caso fijados.

## Phase logging

`POST /api/nutrition/entries/recipe` en `entries.py`, con el mismo router, CSRF y sesión. Cuerpo `{date, meal_id, recipe_id, servings}`; validación estricta como `common()`: cuerpo objeto, fecha `YYYY-MM-DD` válida, UUIDs, campos obligatorios presentes, en caso contrario `422 invalid_entry` con `fields`. Orden de errores: forma → `422 future_date` (fecha posterior a hoy en la zona del miembro) → `404` para etiqueta o receta ajena o inexistente (`meal_or_404` y una consulta directa de `NutritionRecipe` por UUID y `member_id`; `recipe_or_404` recibe la cadena original y `identifier()` ya devuelve un `UUID`, por lo que no se le pasa el valor analizado) → `422 invalid_quantity` para `servings` no numéricas, booleanas, cero, negativas o con más de cuatro decimales (`number(..., positive=True)`). No se crea ninguna fila en cualquier error.

Con receta válida: calcular `recipe_values(_items(db, recipe), recipe.servings)` con los alimentos actuales (se expone `_items` de `recipes.py` con un nombre público, `recipe_items`, y se reutiliza), tomar `per_serving`, crear `NutritionEntry(source='manual', name=recipe.name, unit='serving', quantity=servings, recipe_id=recipe.id, serving_size=100, basis=None, base_*=per_serving…)`, `compute(entry)`, confirmar y devolver `serialized(entry)` con `recipe_id`. `calc.serialized` y `EntryOut` añaden `recipe_id` (UUID nulo). `compute()` no cambia.

Tests exactos en `tests.test_rec_log`: `test_a_recipe_is_logged_by_servings_as_a_snapshot` registra media ración o la porción de la receta de referencia y comprueba 201, `source: manual`, `unit: serving`, `recipe_id`, 108.5 kcal y que `GET /nutrition/day` la lista en Desayuno con el nombre de la receta y totales coherentes; `test_a_recipe_entry_needs_valid_servings_date_and_owners` comprueba 0, negativo, texto y booleano → `invalid_quantity`, fecha futura → `future_date`, receta y etiqueta de otro miembro y UUIDs inexistentes → 404, y que el recuento de entradas no cambia; `test_editing_a_recipe_entry_recomputes_from_its_snapshot` registra 1 ración, hace `PATCH quantity=2`, comprueba 434 kcal y todos los macros, edita la receta y comprueba que la entrada no cambia.

## Phase lifecycle

`delete_recipe` actualiza antes de borrar `NutritionEntry.recipe_id = None` de las entradas del miembro que apuntan a la receta (mismo patrón que `foods.py`), de modo que `204` no depende de que las claves externas estén activas y la entrada conserva nombre, cantidad y valores. `PATCH`/`PUT` de receta no toca entradas.

Tests exactos: en `tests.test_rec_recipes`, `test_deleting_a_recipe_keeps_the_logged_entries` registra una receta, la borra, comprueba `204`, y que la entrada del día conserva nombre y valores con `recipe_id` nulo y que la receta ya no existe. En `tests.test_rec_log`, `test_recipe_entries_keep_the_snapshot_when_the_recipe_changes` registra una receta y, tras editar un alimento ingrediente, editar la receta y borrarla, comprueba tras cada paso que nombre, cantidad y valores de la entrada son idénticos; completa el aporte de REC-011 acordado con Igor (T01 prueba el recálculo, T02 el snapshot).

## Phase contract

Sin cambios en el contrato ni en `contracts.lock`: T01 ya fijó 337f60c. Ampliar `test_openapi_describes_the_recipe_routes` o añadir una prueba para `POST /api/nutrition/entries/recipe` (`201`) y para `recipe_id` en el esquema de entrada, y `test_nut_access` para el `401` sin sesión de la ruta nueva y el rechazo CSRF.

## Partes de verificación

| Caso | Aporte comprobado en T02 | Test exacto |
| --- | --- | --- |
| REC-007 | Borrar la receta devuelve 204 y la entrada conserva nombre y valores | `tests.test_rec_recipes::test_deleting_a_recipe_keeps_the_logged_entries` |
| REC-013 | Registro por porciones como snapshot con referencia y aparece en el día | `tests.test_rec_log::test_a_recipe_is_logged_by_servings_as_a_snapshot` |
| REC-014 | Snapshot intacto tras editar alimento, editar y borrar la receta | `tests.test_rec_log::test_recipe_entries_keep_the_snapshot_when_the_recipe_changes` |
| REC-015 | 422 `invalid_quantity` y `future_date`, 404 ajenos y sin entrada creada | `tests.test_rec_log::test_a_recipe_entry_needs_valid_servings_date_and_owners` |
| REC-016 | Cambiar a 2 raciones da 434 kcal y editar la receta no la altera | `tests.test_rec_log::test_editing_a_recipe_entry_recomputes_from_its_snapshot` |
