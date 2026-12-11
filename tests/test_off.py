from datetime import timedelta

import httpx
import pytest

from app.off import client as off_client
from app.off import config as off_config
from tests.test_rtn import member_client

AVENA = '8410000001013'
GALLETAS = '8410000001020'
BEBIDA = '8410000001037'
INCOHERENT = '8410000001044'

PRODUCTS = {
    AVENA: {'code': AVENA, 'product_name': 'Avena integral', 'brands': 'Marca Ejemplo, Otra', 'quantity': '500 g',
            'serving_quantity': 40, 'nutriments': {'energy-kcal_100g': 372, 'proteins_100g': 13.5,
                                                   'carbohydrates_100g': 58.7, 'fat_100g': 7, 'fiber_100g': 10}},
    GALLETAS: {'code': GALLETAS, 'product_name': 'Galletas de avena', 'brands': 'Marca Ejemplo',
               'nutriments': {'energy-kcal_100g': 480, 'proteins_100g': 6}},
    BEBIDA: {'code': BEBIDA, 'product_name': 'Bebida de avena', 'quantity': '1 l', 'serving_quantity': 0,
             'nutriments': {'energy-kcal_100g': 46, 'proteins_100g': 1, 'carbohydrates_100g': 6.7, 'fat_100g': 1.5}},
    INCOHERENT: {'code': INCOHERENT, 'product_name': 'Dudoso',
                 'nutriments': {'energy-kcal_100g': 900, 'proteins_100g': 10, 'carbohydrates_100g': 10, 'fat_100g': 5}},
}


def found(code):
    return httpx.Response(200, json={'code': code, 'status': 1, 'product': PRODUCTS[code]})


class Off:
    """Simulated OFF: records (clock time, request) and answers from a handler."""

    def __init__(self, clock, handler):
        self.clock, self.handler, self.calls = clock, handler, []

    def __call__(self, request):
        self.calls.append((self.clock.now(), request))
        result = self.handler(request)
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def count(self):
        return len(self.calls)


@pytest.fixture(autouse=True)
def simulated_off(monkeypatch, fake_clock):
    off_client.reset()
    state = {'off': None}

    def transport():
        assert state['off'] is not None, 'a test tried to reach OFF without a simulated transport'
        return httpx.MockTransport(state['off'])

    monkeypatch.setattr(off_client, 'get_transport', transport)
    monkeypatch.setattr(off_client, 'sleep', lambda seconds: fake_clock.advance(timedelta(seconds=seconds)))
    monkeypatch.setenv('FITOS_OFF_BASE_URL', 'http://off.test')
    monkeypatch.delenv('FITOS_OFF_USER_AGENT', raising=False)
    monkeypatch.delenv('FITOS_OFF_TIMEOUT_SECONDS', raising=False)

    def install(handler):
        state['off'] = Off(fake_clock, handler)
        return state['off']

    yield install
    off_client.reset()


def lookup(client, code=AVENA):
    return client.get(f'/api/nutrition/off/products/{code}')


def test_every_request_to_the_service_carries_the_explicit_user_agent(member_client, simulated_off, monkeypatch):
    monkeypatch.setenv('FITOS_OFF_USER_AGENT', 'FitOS/0.1 (test)')
    off = simulated_off(lambda request: found(AVENA))
    member_client.headers['Authorization'] = 'Bearer member-secret'
    assert lookup(member_client).status_code == 200
    assert off.count == 1
    request = off.calls[0][1]
    assert request.method == 'GET'
    assert request.url.path == '/api/v2/product/8410000001013.json'
    assert request.headers['user-agent'] == 'FitOS/0.1 (test)'
    assert 'cookie' not in request.headers
    assert 'authorization' not in request.headers
    assert 'x-csrf-token' not in request.headers
    assert 'origin' not in request.headers
    assert request.url.params['fields'] == 'code,product_name,brands,quantity,serving_quantity,nutriments'


def test_the_service_url_comes_from_fitos_off_base_url(member_client, simulated_off, monkeypatch):
    assert off_config.off_settings()['base_url'] == 'http://off.test'
    monkeypatch.delenv('FITOS_OFF_BASE_URL')
    assert off_config.off_settings()['base_url'] == 'https://world.openfoodfacts.org'
    monkeypatch.setenv('FITOS_OFF_BASE_URL', 'http://off.test/')
    off = simulated_off(lambda request: found(AVENA))
    assert lookup(member_client).status_code == 200
    assert str(off.calls[0][1].url).startswith('http://off.test/api/v2/product/')


def test_a_timeout_is_retried_once_and_then_reported_as_unavailable(member_client, simulated_off):
    off = simulated_off(lambda request: httpx.ReadTimeout('no answer', request=request))
    response = lookup(member_client)
    assert response.status_code == 503
    assert response.json() == {'error': {'code': 'off_unavailable', 'reason': 'timeout', 'retry_after_s': 5}}
    assert response.headers['retry-after'] == '5'
    assert off.count == 2
    assert off.calls[1][0] - off.calls[0][0] == timedelta(seconds=1)


def test_a_429_is_honored_for_its_retry_after_seconds(member_client, simulated_off, fake_clock):
    off = simulated_off(lambda request: httpx.Response(429, headers={'Retry-After': '20'}))
    first = lookup(member_client)
    assert first.status_code == 503
    assert first.json()['error'] == {'code': 'off_unavailable', 'reason': 'rate_limited', 'retry_after_s': 20}
    assert first.headers['retry-after'] == '20'
    assert off.count == 1
    fake_clock.advance(timedelta(seconds=10))
    second = lookup(member_client)
    assert second.status_code == 503
    assert second.json()['error']['retry_after_s'] == 10
    assert second.headers['retry-after'] == '10'
    assert off.count == 1
    fake_clock.advance(timedelta(seconds=11))
    lookup(member_client)
    assert off.count == 2


def test_repeated_failures_back_off_at_5_10_and_20_seconds(member_client, simulated_off, fake_clock):
    mode = {'up': False}
    off = simulated_off(lambda request: found(AVENA) if mode['up'] else httpx.Response(500))

    def failing(expected_wait, expected_calls):
        response = lookup(member_client)
        assert response.status_code == 503
        assert response.json()['error'] == {'code': 'off_unavailable', 'reason': 'error', 'retry_after_s': expected_wait}
        assert off.count == expected_calls

    failing(5, 2)
    assert lookup(member_client).json()['error']['retry_after_s'] == 5
    assert off.count == 2
    fake_clock.advance(timedelta(seconds=5))
    failing(10, 4)
    fake_clock.advance(timedelta(seconds=4))
    assert lookup(member_client).status_code == 503
    assert off.count == 4
    fake_clock.advance(timedelta(seconds=6))
    failing(20, 6)
    fake_clock.advance(timedelta(seconds=20))
    mode['up'] = True
    assert lookup(member_client).status_code == 200
    assert off.count == 7
    mode['up'] = False
    failing(5, 9)


def test_the_open_food_facts_routes_require_a_session(client, simulated_off):
    off = simulated_off(lambda request: found(AVENA))
    assert client.get(f'/api/nutrition/off/products/{AVENA}').status_code == 401
    assert client.get('/api/nutrition/off/search', params={'q': 'avena'}).status_code == 401
    assert client.post('/api/nutrition/foods/off', json={'code': AVENA}).status_code == 401
    assert off.count == 0


def test_a_product_is_found_by_its_barcode(member_client, simulated_off):
    simulated_off(lambda request: found(AVENA))
    response = lookup(member_client)
    assert response.status_code == 200
    assert response.json() == {
        'code': AVENA, 'name': 'Avena integral', 'brand': 'Marca Ejemplo', 'basis': 'g',
        'kcal': 372, 'protein': 13.5, 'carbs': 58.7, 'fat': 7, 'fiber': 10, 'serving_size': 40,
        'complete': True, 'missing': [], 'coherence_warning': False,
        'source_url': 'https://world.openfoodfacts.org/product/8410000001013',
        'attribution': 'Datos de Open Food Facts (ODbL)', 'saved_food_id': None, 'cached': False}


def test_a_liquid_product_is_per_100_ml(member_client, simulated_off):
    simulated_off(lambda request: found(request.url.path.split('/')[-1][:-5]))
    liquid = lookup(member_client, BEBIDA).json()
    assert liquid['basis'] == 'ml'
    assert liquid['serving_size'] is None
    solid = lookup(member_client, AVENA).json()
    assert solid['basis'] == 'g'
    assert lookup(member_client, INCOHERENT).json()['basis'] == 'g'
    assert lookup(member_client, GALLETAS).json()['serving_size'] is None


def test_an_unknown_code_is_not_found_and_not_cached(member_client, simulated_off):
    off = simulated_off(lambda request: httpx.Response(404, json={'status': 0, 'status_verbose': 'product not found'}))
    for _ in range(2):
        response = lookup(member_client, '8412345678905')
        assert response.status_code == 404
        assert response.json() == {'error': {'code': 'product_not_found'}}
    assert off.count == 2
    on_200 = simulated_off(lambda request: httpx.Response(200, json={'status': 0}))
    assert lookup(member_client, '8412345678905').status_code == 404
    assert on_200.count == 1


def test_a_malformed_barcode_is_rejected_without_calling_the_service(member_client, simulated_off):
    off = simulated_off(lambda request: found(AVENA))
    for code in ('12345', '84100000010a', '841000000101012', '%20%20', ''):
        response = lookup(member_client, code)
        assert response.status_code == 422, code
        assert response.json() == {'error': {'code': 'invalid_barcode'}}
    assert off.count == 0
    off2 = simulated_off(lambda request: httpx.Response(404, json={'status': 0}))
    for code in ('84100009', '841000000108', '8410000001013', '84100000010107'):
        assert lookup(member_client, code).status_code == 404, code
    assert off2.count == 4


def test_an_incomplete_product_is_labeled_and_keeps_its_gaps(member_client, simulated_off):
    simulated_off(lambda request: found(GALLETAS))
    body = lookup(member_client, GALLETAS).json()
    assert body['complete'] is False
    assert body['missing'] == ['carbs', 'fat']
    assert (body['kcal'], body['protein']) == (480, 6)
    assert body['carbs'] is None and body['fat'] is None and body['fiber'] is None
    assert body['coherence_warning'] is False


def test_values_that_do_not_add_up_are_flagged(member_client, simulated_off):
    simulated_off(lambda request: found(request.url.path.split('/')[-1][:-5]))
    assert lookup(member_client, INCOHERENT).json()['coherence_warning'] is True
    assert lookup(member_client, AVENA).json()['coherence_warning'] is False


def test_other_failures_are_reported_as_error_without_retry(member_client, simulated_off, fake_clock):
    off = simulated_off(lambda request: httpx.Response(403, json={'x': 1}))
    assert lookup(member_client).json()['error']['reason'] == 'error'
    assert off.count == 1
    fake_clock.advance(timedelta(seconds=5))
    off = simulated_off(lambda request: httpx.Response(200, content=b'<html>'))
    assert lookup(member_client).json()['error'] == {'code': 'off_unavailable', 'reason': 'error', 'retry_after_s': 10}


def test_a_429_on_the_retry_is_honored_without_counting_a_failure(member_client, simulated_off):
    answers = iter([httpx.Response(500), httpx.Response(429)])
    off = simulated_off(lambda request: next(answers))
    body = lookup(member_client).json()['error']
    assert (body['reason'], body['retry_after_s']) == ('rate_limited', 30)
    assert off.count == 2
    assert off_client.gate.failures == 0


def test_string_numbers_and_booleans_in_the_product(member_client, simulated_off):
    raw = {'product_name': '  ' + 'x' * 130, 'brands': ' ' + 'b' * 130 + ',z', 'quantity': '33 CL', 'serving_quantity': '25',
           'nutriments': {'energy-kcal_100g': '100', 'proteins_100g': True, 'carbohydrates_100g': -1, 'fat_100g': 'abc'}}
    simulated_off(lambda request: httpx.Response(200, json={'status': 1, 'product': raw}))
    body = lookup(member_client).json()
    assert len(body['name']) == 120 and len(body['brand']) == 120
    assert body['basis'] == 'ml' and body['serving_size'] == 25 and body['kcal'] == 100
    assert body['missing'] == ['protein', 'carbs', 'fat']


def test_an_attempt_that_exceeds_its_total_time_is_a_timeout(member_client, simulated_off, monkeypatch):
    monkeypatch.setenv('FITOS_OFF_TIMEOUT_SECONDS', '0.001')

    def slow(request):
        import time
        time.sleep(0.01)
        return found(AVENA)

    off = simulated_off(slow)
    body = lookup(member_client).json()['error']
    assert body['reason'] == 'timeout'
    assert off.count == 2
