# T04 · Copia local corregible de un producto de OFF y fuera de recetas (fitos-backend)

## Auditoría y base

Plan de T04 de `10de-open-food-facts` sobre `fitos-backend` `develop` (`8a30435`, cabeza de migraciones `0017_off_product_cache`). Contratos congelados de la propose: `food-search-api` (ya en `contracts/` y `contracts.lock`) y `nutrition-api` (revisión `4fa861d`, sha `f2e5b454…`); la copia local de `contracts/nutrition-api.md` y su entrada en `contracts.lock` están desfasadas respecto a la propose (sin `brand`, `barcode`, `source: off`), por lo que esta tarea las sincroniza con la versión congelada (fase `contracts`). Casos: OFF-024 a OFF-031 y OFF-014 (los de web de OFF-014, 024, 025, 026, 029 y 031 quedan en otras tareas).

Código leído: `app/off/{router,cache,client,product,search}.py` (T01 y T02), `app/nutrition/{foods,recipes,entries,schemas}.py`, `app/models.py` (`NutritionFood`), `app/seed_demo.py` (`reset`), `tests/test_off.py`, `tests/test_migrations.py`, `tests/test_exc.py`, `tests/test_nut_foods.py`, `tests/test_nut_openapi.py`, `tests/test_dem.py`.

## Decisiones locales y suposiciones

Se aplican D04, D05, D08, D09, D10, D11, D12, D16, D18, D20.

1. Columnas `nutrition_foods.brand` (String 120, nullable) y `barcode` (String 14, nullable). Un alimento manual las deja a `null`; una copia lleva `source: off`, la marca del producto (primera de `brands`, ya recortada por `to_product`, o `null`) y el código. Índice único parcial `uq_nutrition_foods_member_barcode` sobre `(member_id, barcode)` donde `barcode is not null` (válido en SQLite y PostgreSQL): garantiza una copia por miembro y código incluso con peticiones concurrentes; otro miembro puede tener la suya. Borrar la copia libera el código.
2. `POST /api/nutrition/foods/off` valida en este orden, sin ninguna petición a OFF antes de la 5: (1) cuerpo objeto con `code` texto, si no `422 invalid_barcode`; (2) `code` con 8, 12, 13 o 14 dígitos, si no `422 invalid_barcode`; (3) `overrides` ausente o `null` es vacío, si no debe ser objeto: `422 invalid_food` con `fields: ["overrides"]`; (4) si el miembro ya tiene una copia con ese código, `409 food_exists {id}` (sin consultar caché ni OFF); (5) el producto sale de la caché fresca o de OFF (`404 product_not_found`, `503 off_unavailable`), con la misma función que la consulta por código (se extrae de `router.py` para compartirla; un producto encontrado se cachea igual); (6) los valores del producto (`name`, `basis`, `kcal`, `protein`, `carbs`, `fat`, `fiber`, `serving_size`, omitiendo los `null`) se mezclan con las claves de `overrides` (solo las claves permitidas; el resto se ignora, y `source`, `brand` y `barcode` nunca se aceptan) y el resultado se valida con `foods.validate(creating=True)`, la misma regla que `POST /nutrition/foods`: un macro que falta y no se corrige da `422 invalid_food {fields}` y no se crea nada; (7) se crea con `source: off`, `brand` y `barcode`; ante `IntegrityError` del índice único se hace rollback y se responde `409 food_exists` con el id de la copia existente. Respuesta `201` con `FoodOut`. Nunca se confía en valores de producto enviados por el cliente. Un `null` en `overrides` para `fiber` o `serving_size` los borra (misma regla que el PATCH de un alimento); para cualquier otro campo es inválido.
3. Producto sin `product_name` (T01 lo devuelve con `name: ""`): el contrato exige nombre de 1 a 120 caracteres tras recortar; sin corrección de `name` el guardado se rechaza con `422 invalid_food` con `fields: ["name"]` y no se crea nada; con `overrides.name` se guarda. Es la lectura más conservadora y no es una laguna del contrato (la regla de validación ya la cubre); decisión local, sin finding.
4. `FoodOut` gana `brand` y `barcode` (todas las rutas de alimentos). `PATCH /nutrition/foods/{id}` ya filtra por la lista de campos editables: `source`, `brand` y `barcode` del cuerpo se ignoran (la copia sigue `off`) y se prueba. Editar o borrar la copia no toca la caché ni llama a OFF; `DELETE` y la protección `food_in_recipe` no cambian (una copia nunca está en recetas).
5. `saved_food_id`: la consulta por código lo rellena con el id de la copia del miembro (`null` si no hay) tanto si se sirve de la caché como de OFF; los items de la búsqueda lo rellenan igual (una consulta por página, solo con los códigos de la página; solo alimentos del propio miembro). Es el campo del contrato; la caché sigue guardando el producto sin datos del miembro.
6. Recetas: `recipes.py` ya rechaza todo alimento con `source != 'manual'` con `422 invalid_ingredients` (POST y PATCH); no cambia de código, solo se prueba (OFF-031). Entradas: `entries.py` ya crea `source: manual` con la instantánea; no cambia, solo se prueba (OFF-029).
7. Migración `0018_food_brand_barcode` encadenada tras `0017_off_product_cache`, una sola cabeza; se actualizan las aserciones de cabeza de `tests/test_migrations.py` y `tests/test_exc.py` (y las que fallen). Se prueba también en PostgreSQL 17 efímero real (`upgrade head`, `downgrade -1`, `upgrade head`).
8. Seed demo: `seed_demo.reset` ya borra `nutrition_foods` (test de tablas con `member_id`); no se amplía el seed.
9. Todas las pruebas usan el transporte simulado y la fixture `simulated_off` de T01/T02; ninguna llega a la red.

## Impacto y dependencias

Depende de T02 (integrada). Toca `app/models.py`, `app/off/router.py`, `app/off/search.py` (relleno de `saved_food_id` sin cambiar su firma pública si es posible), `app/nutrition/schemas.py`, un módulo nuevo `app/off/saved.py` y la migración. Sin cambios en `app/main.py` ni `seed_demo.py`. Riesgo: tests existentes que comparan la forma exacta de `FoodOut` u OpenAPI; se actualizan si fallan solo por los campos nuevos.

## Regresión y verificación

Suite completa `default`. Vigilar `tests/test_off.py` (T01/T02, `saved_food_id` sigue `null` sin copia), `tests/test_nut_foods.py`, `tests/test_nut_openapi.py`, `tests/test_rec_recipes.py`, `tests/test_dem.py` y los tests de migraciones. Los nueve enlaces de `verification_parts` aparecen literalmente en el JUnit con classname `tests.test_off`, un test sin parametrizar por caso. Dato persistido: `test_the_food_brand_barcode_migration_keeps_existing_data` (con alimentos previos) está enlazado en la fase `schema`.

## Phase schema

Modelo `NutritionFood` con `brand` y `barcode`, `__table_args__` con el índice único parcial (`sqlite_where` y `postgresql_where`), y migración `alembic/versions/0018_food_brand_barcode.py` (`revision` = nombre del fichero, `down_revision` `0017_off_product_cache`; `batch_alter_table` si hace falta para SQLite). `downgrade` borra el índice y las columnas. Test de migración: parte de `0017_off_product_cache` con miembro y alimento manual previos, sube a head, comprueba filas previas idénticas con `brand`/`barcode` nulos y `source` manual, inserta dos copias `source off` con marca y código (mismo miembro y mismo código fallan; otro miembro funciona), `downgrade` a `0017` (columnas fuera, filas previas y las copias `off` siguen con `source off` y sus valores; marca y código se pierden) y vuelve a subir (las copias quedan con `brand` y `barcode` nulos, sin contar para la regla de una copia por código, lo que se comprueba y queda declarado en la transformación). Se actualizan las aserciones de cabeza.

## Phase save

`app/off/saved.py` con la lógica de guardado y de `saved_food_id`; `app/off/router.py` sustituye el marcador 501 y comparte la carga de producto (caché o servicio) con la consulta; `app/off/search.py`/router rellenan `saved_food_id` en los items; `app/nutrition/schemas.py` añade `brand` y `barcode` a `FoodOut`. Cubre OFF-024 a OFF-030 y OFF-014.

## Phase contracts

`contracts/nutrition-api.md` pasa a ser byte a byte la versión congelada de `fitos-docs` (revisión `4fa861d`, sha `f2e5b454…`) y `contracts.lock` actualiza esa entrada. Cambio mínimo y localizado. `tests/test_nut_openapi.py::test_the_lock_pins_the_nutrition_contract` fija la revisión `337f60c` y el sha `c7374adb`; se actualiza en esta misma fase a `4fa861d` y `f2e5b454…` para que la suite no quede en rojo (y cualquier otro assert del contrato desfasado que falle por la sincronización).

## Phase off_tests

(`tests/test_nut_openapi.py` se toca en la fase `contracts`, no aquí.)

En `tests/test_off.py`, un test sin parametrizar por caso con los nombres exactos:

- OFF-024 `test_a_product_is_saved_as_a_local_copy`: consulta Avena (queda en caché), `POST /foods/off {code}` da 201 con nombre Avena integral, marca Marca Ejemplo, código, `g`, 372, 13.5, 58.7, 7, fibra 10, ración 40 y `source: off`; aparece en `GET /foods`; la fila de caché no cambia.
- OFF-025 `test_a_copy_is_saved_with_corrected_values_and_stays_editable`: guardar con `kcal` 380 y `serving_size` 50 (resto del producto); `PATCH` a 385 da 200 con `source: off`, marca y código intactos aunque el cuerpo los intente cambiar; ninguna petición nueva a OFF.
- OFF-026 `test_a_product_with_missing_macros_is_saved_only_with_corrections`: Galletas sin correcciones da 422 `invalid_food` con `fields` `carbs` y `fat` y cero alimentos; con `carbs` 70 y `fat` 20, 201.
- OFF-027 `test_a_product_is_saved_once_per_member`: segundo guardado 409 `food_exists` con el id de la copia (sin petición nueva a OFF); otro miembro crea la suya con id distinto.
- OFF-028 `test_saving_needs_the_product_from_the_cache_or_the_service`: código no cacheado con servicio caído da 503 `off_unavailable` y no crea nada; otro código cacheado hace 2 h se guarda desde la caché sin petición.
- OFF-029 `test_a_saved_product_is_logged_with_a_computed_snapshot`: guardar Avena, registrar 50 g en Desayuno hoy: 186 kcal, 6.75, 29.35, 3.5 y fibra 5 con `source: manual`; editar la copia a 400 kcal no cambia la entrada.
- OFF-030 `test_a_copy_belongs_to_its_member`: otro miembro hace PATCH y DELETE por id (404) y `GET /foods` no la lista; la copia sigue intacta.
- OFF-031 `test_a_copy_cannot_be_a_recipe_ingredient`: receta con la copia 422 `invalid_ingredients` (POST), PATCH igual, con un alimento manual 201.
- OFF-014 `test_a_looked_up_product_shows_the_member_s_copy`: antes de guardar `saved_food_id` es `null`; tras guardar, la consulta (de caché) devuelve el id de la copia; la de otro miembro sigue `null`.

Auxiliares sin enlace a caso: producto sin nombre da 422 con `name` y con `overrides.name` se guarda; código y cuerpo inválidos dan 422 sin llamar a OFF y sin sesión/CSRF falla como el resto; la búsqueda rellena `saved_food_id`; una carrera por el índice único responde 409.
