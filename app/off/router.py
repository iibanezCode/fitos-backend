import re

from fastapi import APIRouter, Body, Depends

from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.nutrition.schemas import FoodOut
from app.off import cache, client, saved, search
from app.off.product import FIELDS, has_name, to_product
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])
BARCODE = re.compile(r'[0-9]{8}|[0-9]{12}|[0-9]{13}|[0-9]{14}')


@router.get('/off/products/')
def product_without_code(member=Depends(current_member)):
    raise ApiError(422, 'invalid_barcode')


def load_raw(db, code):
    """The raw product from the fresh cache or from the service, with whether the cache served it."""
    fresh = cache.get_fresh(db, code)
    if fresh is not None:
        if not has_name(fresh):
            raise ApiError(404, 'product_not_found')
        return fresh, True
    data = client.fetch_json(f'/api/v2/product/{code}.json', {'fields': FIELDS})
    raw = data.get('product')
    if data.get('status') != 1 or not isinstance(raw, dict):
        raise ApiError(404, 'product_not_found')
    if not has_name(raw):
        raise ApiError(404, 'product_not_found')
    cache.store(db, code, raw)
    return raw, False


@router.get('/off/products/{code}')
def product_by_code(code: str, member=Depends(current_member), db: Session = Depends(get_db)):
    if not BARCODE.fullmatch(code):
        raise ApiError(422, 'invalid_barcode')
    raw, cached = load_raw(db, code)
    product = to_product(code, raw)
    product['saved_food_id'] = saved.saved_ids(db, member, [code]).get(code)
    return {**product, 'cached': cached}


@router.get('/off/search')
def search_products(q: str = '', page: str = '1', member=Depends(current_member), db: Session = Depends(get_db)):
    result = search.search(q, page)
    ids = saved.saved_ids(db, member, [item['code'] for item in result['items']])
    for item in result['items']:
        item['saved_food_id'] = ids.get(item['code'])
    return result


@router.post('/foods/off', response_model=FoodOut, status_code=201)
def save_product(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    code, overrides = saved.parse_request(body, BARCODE)
    existing = saved.copy_of(db, member, code)
    if existing is not None:
        raise ApiError(409, 'food_exists', id=str(existing.id))
    raw, _ = load_raw(db, code)
    return saved.save(db, member, code, raw, overrides)
