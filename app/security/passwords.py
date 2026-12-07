from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError

_hasher = PasswordHasher()
_dummy = _hasher.hash('dummy password for timing')
def hash_password(password): return _hasher.hash(password)
def verify_password(password, encoded):
    try: return _hasher.verify(encoded, password)
    except (VerifyMismatchError, InvalidHashError): return False
def dummy_verify(password): return verify_password(password, _dummy)
