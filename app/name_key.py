"""Comparison key of an exercise name: decomposed, accent-free, case-folded, trimmed, one space between words."""
import unicodedata


def name_key(name):
    decomposed = unicodedata.normalize('NFKD', name)
    stripped = ''.join(c for c in decomposed if not unicodedata.combining(c))
    return ' '.join(stripped.casefold().split())
