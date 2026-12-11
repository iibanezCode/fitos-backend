from datetime import timedelta

import httpx
import pytest

from app.off import client as off_client
from app.off import config as off_config
from app.models import OffProductCache
from tests.test_auth_session import login
from tests.test_rtn import member_client, headers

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
    fake_clock.advance(timedelta(hours=25))  # the cached product has expired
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


def test_only_a_number_followed_by_ml_cl_or_l_is_a_liquid(member_client, simulated_off):
    liquids = {'8410000001101': '1 l', '8410000001102': '330 ml', '8410000001103': '33 cl', '8410000001104': '1,5L'}
    solids = {'8410000001111': '500 g', '8410000001112': 'Pack de papel', '8410000001113': 'l', '8410000001114': None}
    for code, quantity in {**liquids, **solids}.items():
        raw = {'code': code, 'product_name': 'Producto', 'nutriments': {'energy-kcal_100g': 46}}
        if quantity is not None:
            raw['quantity'] = quantity
        PRODUCTS[code] = raw
    PRODUCTS['8410000001115'] = {**PRODUCTS[BEBIDA], 'code': '8410000001115', 'quantity': '1 l', 'serving_quantity': 0}
    try:
        serve_all(simulated_off)
        for code in liquids:
            assert lookup(member_client, code).json()['basis'] == 'ml', code
        for code in solids:
            assert lookup(member_client, code).json()['basis'] == 'g', code
        assert lookup(member_client, '8410000001115').json()['serving_size'] is None
    finally:
        for code in [*liquids, *solids, '8410000001115']:
            del PRODUCTS[code]


def test_a_product_with_no_name_is_not_found_and_cannot_be_saved(member_client, simulated_off, engine, fake_clock):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    absent, blank, cached = '8410000001099', '8410000001098', '8410000001097'
    macros = {'energy-kcal_100g': 100, 'proteins_100g': 1, 'carbohydrates_100g': 20, 'fat_100g': 1}
    PRODUCTS[absent] = {'code': absent, 'nutriments': macros}
    PRODUCTS[blank] = {'code': blank, 'product_name': '   ', 'nutriments': macros}
    try:
        off = serve_all(simulated_off)
        for code in (absent, blank):
            for _ in range(2):
                response = lookup(member_client, code)
                assert response.status_code == 404
                assert response.json() == {'error': {'code': 'product_not_found'}}
        assert off.count == 4
        with Session(engine) as db:
            assert db.scalars(select(OffProductCache)).all() == []
            db.add(OffProductCache(code=cached, product={'code': cached, 'nutriments': macros},
                                   fetched_at=fake_clock.now()))
            db.commit()
        calls = off.count
        assert lookup(member_client, cached).status_code == 404
        assert save(member_client, cached, name='Mi producto').status_code == 404
        assert off.count == calls
        refused = save(member_client, absent, name='Mi producto')
        assert refused.status_code == 404
        assert refused.json() == {'error': {'code': 'product_not_found'}}
        assert save(member_client, blank, name='Mi producto').status_code == 404
        assert member_client.get('/api/nutrition/foods').json() == []
        nameless_search = [PRODUCTS[absent], PRODUCTS[blank], PRODUCTS[AVENA]]
        simulated_off(lambda request: search_answer(nameless_search))
        assert [item['code'] for item in find(member_client).json()['items']] == [AVENA]
    finally:
        del PRODUCTS[absent], PRODUCTS[blank]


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


def search_answer(products, count=None):
    return httpx.Response(200, json={'count': len(products) if count is None else count, 'page': 1,
                                     'page_size': 20, 'products': products})


def find(client, q='avena', page=None):
    params = {'q': q} if page is None else {'q': q, 'page': page}
    return client.get('/api/nutrition/off/search', params=params)


def cached_rows(engine):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        return list(db.scalars(select(OffProductCache)))


def test_a_found_product_is_cached_for_24_hours(member_client, simulated_off, fake_clock):
    off = simulated_off(lambda request: found(AVENA))
    first = lookup(member_client)
    assert first.status_code == 200 and first.json()['cached'] is False
    assert off.count == 1
    fake_clock.advance(timedelta(hours=23, minutes=59))
    second = lookup(member_client)
    assert second.status_code == 200 and second.json()['cached'] is True
    assert {**second.json(), 'cached': False} == first.json()
    assert off.count == 1
    fake_clock.advance(timedelta(minutes=2))
    third = lookup(member_client)
    assert third.json()['cached'] is False
    assert off.count == 2
    assert lookup(member_client).json()['cached'] is True
    assert off.count == 2


def test_an_old_cached_product_is_not_served_when_the_service_fails(member_client, simulated_off, fake_clock):
    simulated_off(lambda request: found(AVENA))
    assert lookup(member_client).status_code == 200
    fake_clock.advance(timedelta(hours=25))
    off = simulated_off(lambda request: httpx.Response(500))
    response = lookup(member_client)
    assert response.status_code == 503
    assert response.json() == {'error': {'code': 'off_unavailable', 'reason': 'error', 'retry_after_s': 5}}
    assert 'name' not in response.text and AVENA not in response.text
    assert off.count == 2


def test_searches_are_never_cached(member_client, simulated_off, engine):
    off = simulated_off(lambda request: search_answer([PRODUCTS[AVENA], PRODUCTS[BEBIDA]]) if request.url.path == '/cgi/search.pl'
                        else found(AVENA))
    assert find(member_client).status_code == 200
    assert find(member_client).status_code == 200
    assert off.count == 2
    assert cached_rows(engine) == []
    response = lookup(member_client, AVENA)
    assert response.status_code == 200 and response.json()['cached'] is False
    assert off.count == 3
    assert off.calls[-1][1].url.path == f'/api/v2/product/{AVENA}.json'


def test_a_search_returns_products_in_the_service_order(member_client, simulated_off):
    order = [PRODUCTS[AVENA], PRODUCTS[BEBIDA], PRODUCTS[GALLETAS]]
    simulated_off(lambda request: search_answer(order))
    response = find(member_client)
    assert response.status_code == 200
    body = response.json()
    assert (body['query'], body['page'], body['page_size'], body['total'], body['has_more']) == ('avena', 1, 20, 3, False)
    assert [item['name'] for item in body['items']] == ['Avena integral', 'Bebida de avena', 'Galletas de avena']
    assert [item['code'] for item in body['items']] == [AVENA, BEBIDA, GALLETAS]
    assert body['items'][-1]['complete'] is False
    assert body['items'][0]['saved_food_id'] is None


def test_a_search_matches_the_brand(member_client, simulated_off):
    off = simulated_off(lambda request: search_answer([PRODUCTS[AVENA], PRODUCTS[GALLETAS]]))
    response = find(member_client, '  Marca Ejemplo ')
    assert response.status_code == 200
    params = off.calls[0][1].url.params
    assert off.calls[0][1].url.path == '/cgi/search.pl'
    assert params['search_terms'] == 'Marca Ejemplo'
    assert params['page_size'] == '20' and params['page'] == '1'
    assert params['json'] == '1' and params['search_simple'] == '1' and params['action'] == 'process'
    assert [item['brand'] for item in response.json()['items']] == ['Marca Ejemplo', 'Marca Ejemplo']
    assert response.json()['query'] == 'Marca Ejemplo'


def test_a_search_is_paged_by_20(member_client, simulated_off):
    def handler(request):
        page = int(request.url.params['page'])
        size = {1: 20, 2: 20, 3: 5}[page]
        return search_answer([{**PRODUCTS[AVENA], 'code': f'84100000{page}{n:04d}'} for n in range(size)], count=45)

    off = simulated_off(handler)
    first = find(member_client, page=1).json()
    assert len(first['items']) == 20 and first['has_more'] is True and first['total'] == 45 and first['page'] == 1
    third = find(member_client, page=3).json()
    assert len(third['items']) == 5 and third['has_more'] is False and third['page'] == 3
    assert off.calls[1][1].url.params['page'] == '3'
    for page in ('0', 'x'):
        response = find(member_client, page=page)
        assert response.status_code == 422
        assert response.json() == {'error': {'code': 'invalid_page'}}
    assert off.count == 2


def test_a_query_shorter_than_2_or_longer_than_100_characters_is_rejected(member_client, simulated_off):
    off = simulated_off(lambda request: search_answer([]))
    for text in ('   ', 'a', 'a' * 101):
        response = find(member_client, text)
        assert response.status_code == 422
        assert response.json() == {'error': {'code': 'invalid_query'}}
    assert member_client.get('/api/nutrition/off/search').status_code == 422
    assert off.count == 0
    assert find(member_client, 'a' * 100).status_code == 200
    assert off.count == 1


def test_a_search_with_no_products_is_empty_and_not_unavailable(member_client, simulated_off):
    simulated_off(lambda request: search_answer([]))
    response = find(member_client, 'zzzxq')
    assert response.status_code == 200
    body = response.json()
    assert body['items'] == [] and body['total'] == 0 and body['has_more'] is False


def test_products_with_no_name_or_code_are_left_out(member_client, simulated_off):
    nameless = {k: v for k, v in PRODUCTS[GALLETAS].items() if k != 'product_name'}
    codeless = {k: v for k, v in PRODUCTS[BEBIDA].items() if k != 'code'}
    simulated_off(lambda request: search_answer([PRODUCTS[AVENA], nameless, codeless, PRODUCTS[INCOHERENT]]))
    body = find(member_client).json()
    assert [item['code'] for item in body['items']] == [AVENA, INCOHERENT]
    assert body['total'] == 4


def test_an_unavailable_service_is_never_an_empty_search(member_client, simulated_off):
    off = simulated_off(lambda request: httpx.ReadTimeout('slow'))
    response = find(member_client)
    assert response.status_code == 503
    assert response.json() == {'error': {'code': 'off_unavailable', 'reason': 'timeout', 'retry_after_s': 5}}
    assert response.headers['retry-after'] == '5'
    assert off.count == 2


def test_an_unreadable_search_answer_is_unavailable_and_backs_off(member_client, simulated_off, fake_clock):
    answers = [{'count': 'x', 'products': []}, {'count': 1.5, 'products': []}, {'count': True, 'products': []},
               {'count': 2, 'products': 'no'}, {'count': -1, 'products': []}]
    off = simulated_off(lambda request: httpx.Response(200, json=answers[0]))
    first = find(member_client)
    assert first.status_code == 503 and first.json()['error']['reason'] == 'error'
    assert first.json()['error']['retry_after_s'] == 5
    assert off.count == 1
    fake_clock.advance(timedelta(seconds=5))
    second = find(member_client)
    assert second.json()['error']['retry_after_s'] == 10
    for answer in answers[1:]:
        fake_clock.advance(timedelta(seconds=60))
        off.handler = lambda request, answer=answer: httpx.Response(200, json=answer)
        assert find(member_client).status_code == 503


def test_search_items_that_are_not_products_are_left_out(member_client, simulated_off):
    odd = [PRODUCTS[AVENA], 'text', None, {**PRODUCTS[BEBIDA], 'code': 8410000001037}, {**PRODUCTS[BEBIDA], 'code': '  '}]
    simulated_off(lambda request: search_answer(odd, count='5'))
    body = find(member_client).json()
    assert [item['code'] for item in body['items']] == [AVENA]
    assert body['total'] == 5


def test_the_search_does_not_write_the_product_cache(member_client, simulated_off, engine):
    simulated_off(lambda request: search_answer([PRODUCTS[AVENA]]))
    assert find(member_client).status_code == 200
    assert cached_rows(engine) == []


# ---- T04: local corrected copies (OFF-024 to OFF-031, OFF-014) ----

SAVE = '/api/nutrition/foods/off'


def save(client, code=AVENA, **overrides):
    body = {'code': code}
    if overrides:
        body['overrides'] = overrides
    return client.post(SAVE, json=body, headers=headers(client))


def serve_all(simulated_off):
    return simulated_off(lambda request: found(request.url.path.split('/')[-1][:-5]))


def other_member(client_factory, outbox, email='other-off@example.com'):
    other = client_factory()
    other.post('/api/auth/register', json={'email': email, 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email=email).status_code == 200
    return other


def test_a_product_is_saved_as_a_local_copy(member_client, simulated_off, engine):
    serve_all(simulated_off)
    assert lookup(member_client).status_code == 200
    before = [(row.code, row.product, row.fetched_at) for row in cached_rows(engine)]
    response = save(member_client)
    assert response.status_code == 201, response.text
    food = response.json()
    assert {key: food[key] for key in ('name', 'brand', 'barcode', 'basis', 'kcal', 'protein', 'carbs', 'fat',
                                       'fiber', 'serving_size', 'source')} == {
        'name': 'Avena integral', 'brand': 'Marca Ejemplo', 'barcode': AVENA, 'basis': 'g', 'kcal': 372,
        'protein': 13.5, 'carbs': 58.7, 'fat': 7, 'fiber': 10, 'serving_size': 40, 'source': 'off'}
    assert member_client.get('/api/nutrition/foods').json() == [food]
    assert [(row.code, row.product, row.fetched_at) for row in cached_rows(engine)] == before


def test_a_copy_is_saved_with_corrected_values_and_stays_editable(member_client, simulated_off):
    off = serve_all(simulated_off)
    lookup(member_client)
    created = save(member_client, kcal=380, serving_size=50)
    assert created.status_code == 201
    food = created.json()
    assert (food['kcal'], food['serving_size'], food['protein'], food['carbs'], food['fat'], food['fiber']) == (
        380, 50, 13.5, 58.7, 7, 10)
    calls = off.count
    edited = member_client.patch('/api/nutrition/foods/' + food['id'], headers=headers(member_client), json={
        'kcal': 385, 'source': 'manual', 'brand': 'Otra', 'barcode': '8410000001020'})
    assert edited.status_code == 200
    assert edited.json()['kcal'] == 385
    assert (edited.json()['source'], edited.json()['barcode'], edited.json()['brand']) == ('off', AVENA, 'Marca Ejemplo')
    assert off.count == calls


def test_a_product_with_missing_macros_is_saved_only_with_corrections(member_client, simulated_off):
    serve_all(simulated_off)
    refused = save(member_client, GALLETAS)
    assert refused.status_code == 422
    assert refused.json() == {'error': {'code': 'invalid_food', 'fields': ['carbs', 'fat']}}
    assert member_client.get('/api/nutrition/foods').json() == []
    created = save(member_client, GALLETAS, carbs=70, fat=20)
    assert created.status_code == 201
    assert (created.json()['kcal'], created.json()['protein'], created.json()['carbs'], created.json()['fat']) == (480, 6, 70, 20)


def test_a_product_is_saved_once_per_member(member_client, client_factory, outbox, simulated_off):
    off = serve_all(simulated_off)
    first = save(member_client)
    assert first.status_code == 201
    calls = off.count
    again = save(member_client)
    assert again.status_code == 409
    assert again.json() == {'error': {'code': 'food_exists', 'id': first.json()['id']}}
    assert off.count == calls
    other = other_member(client_factory, outbox)
    theirs = save(other)
    assert theirs.status_code == 201
    assert theirs.json()['id'] != first.json()['id']
    assert len(member_client.get('/api/nutrition/foods').json()) == 1


def test_saving_needs_the_product_from_the_cache_or_the_service(member_client, simulated_off, engine, fake_clock):
    from app.models import OffProductCache
    from sqlalchemy.orm import Session
    off = simulated_off(lambda request: httpx.Response(500))
    with Session(engine) as db:
        db.add(OffProductCache(code=BEBIDA, product=PRODUCTS[BEBIDA], fetched_at=fake_clock.now() - timedelta(hours=2)))
        db.commit()
    down = save(member_client, AVENA)
    assert down.status_code == 503
    assert down.json()['error']['code'] == 'off_unavailable'
    assert member_client.get('/api/nutrition/foods').json() == []
    calls = off.count
    cached = save(member_client, BEBIDA)
    assert cached.status_code == 201, cached.text
    assert cached.json()['name'] == 'Bebida de avena' and cached.json()['basis'] == 'ml'
    assert off.count == calls


def test_a_saved_product_is_logged_with_a_computed_snapshot(member_client, simulated_off):
    serve_all(simulated_off)
    food = save(member_client).json()
    meal = member_client.get('/api/nutrition/meals').json()[0]
    logged = member_client.post('/api/nutrition/entries', headers=headers(member_client), json={
        'date': '2026-01-01', 'meal_id': meal['id'], 'food_id': food['id'], 'quantity': 50, 'unit': 'g'})
    assert logged.status_code == 201, logged.text
    entry = logged.json()
    assert (entry['kcal'], entry['protein'], entry['carbs'], entry['fat'], entry['fiber'], entry['source']) == (
        186, 6.75, 29.35, 3.5, 5, 'manual')
    assert member_client.patch('/api/nutrition/foods/' + food['id'], headers=headers(member_client),
                               json={'kcal': 400}).status_code == 200
    day = member_client.get('/api/nutrition/day', params={'date': '2026-01-01'}).json()
    rows = [row for label in day['meals'] for row in label['entries']]
    assert [(row['id'], row['kcal']) for row in rows] == [(entry['id'], 186)]


def test_a_copy_belongs_to_its_member(member_client, client_factory, outbox, simulated_off):
    serve_all(simulated_off)
    food = save(member_client).json()
    other = other_member(client_factory, outbox)
    url = '/api/nutrition/foods/' + food['id']
    assert other.patch(url, json={'name': 'X'}, headers=headers(other)).status_code == 404
    assert other.delete(url, headers=headers(other)).status_code == 404
    assert other.get('/api/nutrition/foods').json() == []
    assert other.get('/api/nutrition/foods', params={'q': 'avena'}).json() == []
    assert member_client.get('/api/nutrition/foods').json() == [food]


def test_a_copy_cannot_be_a_recipe_ingredient(member_client, simulated_off):
    serve_all(simulated_off)
    copy = save(member_client).json()
    manual = member_client.post('/api/nutrition/foods', headers=headers(member_client), json={
        'name': 'Avena manual', 'basis': 'g', 'kcal': 372, 'protein': 13.5, 'carbs': 58.7, 'fat': 7}).json()
    recipes = '/api/nutrition/recipes'

    def recipe(food, name='Gachas'):
        return {'name': name, 'servings': 2, 'ingredients': [{'food_id': food['id'], 'quantity': 100, 'unit': 'g'}]}

    refused = member_client.post(recipes, json=recipe(copy), headers=headers(member_client))
    assert refused.status_code == 422
    assert refused.json()['error']['code'] == 'invalid_ingredients'
    created = member_client.post(recipes, json=recipe(manual), headers=headers(member_client))
    assert created.status_code == 201
    edited = member_client.patch(f"{recipes}/{created.json()['id']}", json=recipe(copy), headers=headers(member_client))
    assert edited.status_code == 422
    assert edited.json()['error']['code'] == 'invalid_ingredients'


def test_a_looked_up_product_shows_the_member_s_copy(member_client, client_factory, outbox, simulated_off):
    serve_all(simulated_off)
    assert lookup(member_client).json()['saved_food_id'] is None
    food = save(member_client).json()
    again = lookup(member_client).json()
    assert again['cached'] is True
    assert again['saved_food_id'] == food['id']
    other = other_member(client_factory, outbox)
    assert lookup(other).json()['saved_food_id'] is None
    assert lookup(member_client, BEBIDA).json()['saved_food_id'] is None


def test_saving_rejects_a_bad_code_or_overrides_without_calling_the_service(member_client, simulated_off):
    off = simulated_off(lambda request: found(AVENA))
    for body in ({}, {'code': 8410000001013}, {'code': '123'}, {'code': '84100000010x3'}):
        response = member_client.post(SAVE, json=body, headers=headers(member_client))
        assert response.status_code == 422 and response.json() == {'error': {'code': 'invalid_barcode'}}, body
    response = member_client.post(SAVE, json={'code': AVENA, 'overrides': 'x'}, headers=headers(member_client))
    assert response.status_code == 422 and response.json()['error']['fields'] == ['overrides']
    assert save(member_client, AVENA, kcal=-1).status_code == 422
    assert member_client.post(SAVE, json={'code': AVENA}).status_code == 403
    assert off.count == 1
    assert member_client.get('/api/nutrition/foods').json() == []


def test_a_search_shows_the_member_s_copies(member_client, simulated_off):
    def handler(request):
        if request.url.path == '/cgi/search.pl':
            return httpx.Response(200, json={'count': 2, 'products': [PRODUCTS[AVENA], PRODUCTS[BEBIDA]]})
        return found(request.url.path.split('/')[-1][:-5])
    simulated_off(handler)
    save(member_client)
    items = member_client.get('/api/nutrition/off/search', params={'q': 'avena'}).json()['items']
    assert [item['saved_food_id'] is not None for item in items] == [True, False]


def test_a_manual_food_has_no_brand_or_barcode(member_client):
    food = member_client.post('/api/nutrition/foods', headers=headers(member_client), json={
        'name': 'Pan', 'basis': 'g', 'kcal': 250, 'protein': 9, 'carbs': 49, 'fat': 3}).json()
    assert (food['source'], food['brand'], food['barcode']) == ('manual', None, None)


def test_a_concurrent_second_save_answers_food_exists(member_client, simulated_off, monkeypatch):
    from app.off import saved
    serve_all(simulated_off)
    first = save(member_client).json()
    real = saved.copy_of
    calls = []

    def blind_once(db, member, code):
        calls.append(1)
        return None if len(calls) == 1 else real(db, member, code)

    monkeypatch.setattr(saved, 'copy_of', blind_once)
    again = save(member_client)
    assert again.status_code == 409
    assert again.json() == {'error': {'code': 'food_exists', 'id': first['id']}}
