import hashlib
from pathlib import Path
import yaml
from app.main import app


def test_openapi_describes_the_nutrition_routes():
    paths = app.openapi()['paths']
    expected = {
        ('/api/nutrition/foods', 'get'): '200',
        ('/api/nutrition/foods', 'post'): '201',
        ('/api/nutrition/foods/{id}', 'patch'): '200',
        ('/api/nutrition/foods/{id}', 'delete'): '204',
        ('/api/nutrition/meals', 'get'): '200',
        ('/api/nutrition/meals', 'post'): '201',
        ('/api/nutrition/meals/{id}', 'patch'): '200',
    }
    for (path, method), status in expected.items():
        assert status in paths[path][method]['responses']


def test_the_lock_pins_the_nutrition_contract():
    lock = yaml.safe_load(Path('contracts.lock').read_text())['entries']['nutrition-api.md']
    assert lock['revision'] == '337f60cb16b590fdd7a644cfbc320054ed57c01e'
    assert lock['sha256'] == 'c7374adbd2535a92c4f352697fe9d5ca531cf21388d3f9a3c72cf295b8ce6fa2'
    assert hashlib.sha256(Path('contracts/nutrition-api.md').read_bytes()).hexdigest() == lock['sha256']


def test_openapi_describes_the_entry_and_day_routes():
    paths = app.openapi()['paths']
    for path, method, status in [
        ('/api/nutrition/entries', 'post', '201'),
        ('/api/nutrition/entries/quick', 'post', '201'),
        ('/api/nutrition/entries/{id}', 'patch', '200'),
        ('/api/nutrition/entries/{id}', 'delete', '204'),
        ('/api/nutrition/day', 'get', '200'),
        ('/api/nutrition/meals/{id}', 'delete', '204'),
    ]:
        assert status in paths[path][method]['responses']


def test_openapi_describes_the_recipe_routes():
    paths = app.openapi()['paths']
    for path, method, status in [
        ('/api/nutrition/recipes', 'get', '200'),
        ('/api/nutrition/recipes', 'post', '201'),
        ('/api/nutrition/recipes/{id}', 'get', '200'),
        ('/api/nutrition/recipes/{id}', 'patch', '200'),
        ('/api/nutrition/recipes/{id}', 'delete', '204'),
        ('/api/nutrition/recipes/{id}/duplicate', 'post', '201'),
        ('/api/nutrition/entries/recipe', 'post', '201'),
    ]:
        assert status in paths[path][method]['responses']
    assert 'recipe_id' in app.openapi()['components']['schemas']['EntryOut']['properties']


def test_openapi_describes_the_target_routes():
    schema = app.openapi()
    paths = schema['paths']
    for path, method in [('/api/nutrition/target', 'get'),
                         ('/api/nutrition/target', 'put'),
                         ('/api/nutrition/targets', 'get')]:
        assert '200' in paths[path][method]['responses']
    day = schema['components']['schemas']['DayOut']['properties']
    assert {'target', 'remaining'} <= day.keys()
