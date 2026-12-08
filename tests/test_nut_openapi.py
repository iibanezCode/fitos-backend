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
    assert lock['revision'] == '414cfa5284dec565efcf33403298ac0bc919357d'
    assert lock['sha256'] == '97abdc11379d3ecd16dd59efbecca709cd72bcf17e34b76bd440666737be11ff'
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
