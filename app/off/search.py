import re

from app.errors import ApiError
from app.off import client
from app.off.product import FIELDS, to_product

PAGE_SIZE = 20
PAGE = re.compile(r'[0-9]{1,9}')
COUNT = re.compile(r'[0-9]{1,15}')


def parse_query(q):
    query = q.strip() if isinstance(q, str) else ''
    if not 2 <= len(query) <= 100:
        raise ApiError(422, 'invalid_query')
    return query


def parse_page(page):
    if not PAGE.fullmatch(page) or int(page) < 1:
        raise ApiError(422, 'invalid_page')
    return int(page)


def _count(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and COUNT.fullmatch(value):
        return int(value)
    return None


def _readable(data):
    return isinstance(data.get('products'), list) and _count(data.get('count')) is not None


def _text(value):
    return value.strip() if isinstance(value, str) else ''


def search(q, page):
    query, number = parse_query(q), parse_page(page)
    data = client.fetch_json('/cgi/search.pl', {
        'search_terms': query, 'search_simple': 1, 'action': 'process', 'json': 1,
        'page': number, 'page_size': PAGE_SIZE, 'fields': FIELDS,
    }, validate=_readable)
    total = _count(data['count'])
    items = []
    for raw in data['products']:
        if not isinstance(raw, dict):
            continue
        code, name = _text(raw.get('code')), _text(raw.get('product_name'))
        if code and name:
            items.append(to_product(code, raw))
    return {'query': query, 'page': number, 'page_size': PAGE_SIZE, 'total': total,
            'has_more': number * PAGE_SIZE < total, 'items': items}
