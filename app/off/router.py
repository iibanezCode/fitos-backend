import re

from fastapi import APIRouter, Depends

from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.off import cache, client, search
from app.off.product import FIELDS, to_product
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])
BARCODE = re.compile(r'[0-9]{8}|[0-9]{12}|[0-9]{13}|[0-9]{14}')


@router.get('/off/products/')
def product_without_code(member=Depends(current_member)):
    raise ApiError(422, 'invalid_barcode')


@router.get('/off/products/{code}')
def product_by_code(code: str, member=Depends(current_member), db: Session = Depends(get_db)):
    if not BARCODE.fullmatch(code):
        raise ApiError(422, 'invalid_barcode')
    fresh = cache.get_fresh(db, code)
    if fresh is not None:
        return {**to_product(code, fresh), 'cached': True}
    data = client.fetch_json(f'/api/v2/product/{code}.json', {'fields': FIELDS})
    raw = data.get('product')
    if data.get('status') != 1 or not isinstance(raw, dict):
        raise ApiError(404, 'product_not_found')
    cache.store(db, code, raw)
    return {**to_product(code, raw), 'cached': False}


@router.get('/off/search')
def search_products(q: str = '', page: str = '1', member=Depends(current_member)):
    return search.search(q, page)


# Placeholder so that the route already requires a session (OFF-009); T04 replaces it.
@router.post('/foods/off')
def save_placeholder(member=Depends(current_member)):
    raise ApiError(501, 'not_implemented')
