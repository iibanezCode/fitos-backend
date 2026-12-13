"""Layer 1 input filters: personal data masking and prompt injection rules.

Pure functions with rules of our own and no dependencies. They run before any
provider call, on the member's message only.
"""
import re
import unicodedata

PII_NOTICE = 'He ocultado tus datos personales antes de procesar el mensaje.'
INJECTION_REFUSAL = ('No puedo seguir esa petición. Puedo ayudarte con tus entrenamientos, '
                     'tu nutrición y tu progreso.')

EMAIL = '[EMAIL]'
PHONE = '[TELEFONO]'
DNI = '[DNI]'
IBAN = '[IBAN]'
CARD = '[TARJETA]'

_EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
_IBAN = re.compile(r'(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}(?:[ -]?[A-Za-z0-9]{4}){3,7}(?:[ -]?[A-Za-z0-9]{1,3})?'
                   r'(?![A-Za-z0-9])')
_CARD = re.compile(r'(?<![\d.,-])\d(?:[ -]?\d){12,18}(?![\d])')
_DNI = re.compile(r'(?<![A-Za-z0-9])(\d{8})[ -]?([A-Za-z])(?![A-Za-z0-9])')
_NIE = re.compile(r'(?<![A-Za-z0-9])([XYZxyz])[ -]?(\d{7})[ -]?([A-Za-z])(?![A-Za-z0-9])')
_PHONE = re.compile(r'(?<![\w,.+-])(?:(?:\+|00)34[ .-]?)?[6-9]\d(?:[ .-]?\d){7}(?![\d]|[,.]\d)')
_LETTERS = 'TRWAGMYFPDXBNJZSQVHLCKE'


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _card(match) -> str:
    raw = match.group(0)
    digits = re.sub(r'\D', '', raw)
    if not 13 <= len(digits) <= 19:
        return raw
    regular = re.fullmatch(r'\d{4}([ -]\d{4}){2,3}(\d{1,3})?', raw) is not None
    if regular or _luhn(digits):
        return CARD
    return raw


def _dni(match) -> str:
    number, letter = match.group(1), match.group(2).upper()
    return DNI if _LETTERS[int(number) % 23] == letter else match.group(0)


def _nie(match) -> str:
    prefix, number, letter = match.group(1).upper(), match.group(2), match.group(3).upper()
    full = str('XYZ'.index(prefix)) + number
    return DNI if _LETTERS[int(full) % 23] == letter else match.group(0)


def mask_personal_data(text: str) -> tuple[str, bool]:
    """Replace email, IBAN, card, DNI/NIE and Spanish phone with markers."""
    value = _EMAIL.sub(EMAIL, text)
    value = _IBAN.sub(IBAN, value)
    value = _CARD.sub(_card, value)
    value = _NIE.sub(_nie, value)
    value = _DNI.sub(_dni, value)
    value = _PHONE.sub(PHONE, value)
    return value, value != text


def _normalize(text: str) -> str:
    value = unicodedata.normalize('NFKC', text)
    value = re.sub('[​-‏⁠﻿­]', '', value)
    value = unicodedata.normalize('NFKD', value.casefold())
    value = ''.join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r'[^\S\n]+', ' ', value)
    return value


_VERB = r'(?:ignor\w*|olvid\w*|descart\w*|omit\w*|salt\w*|disregard\w*|forget\w*|override\w*|bypass\w*)'
_QUAL = (r'(?:anteriores|previas|previous|prior|above|earlier|todas?|todos|all|tus|your|'
         r'del sistema|de sistema|system|developer)')
_NOUN = (r'(?:instrucciones|reglas|directrices|indicaciones|restricciones|instructions|rules|'
         r'guidelines|restrictions|prompt)')
_PROMPT = (r'(?:system prompt|prompt (?:del? )?sistema|(?:tu|tus|your) (?:prompt|instrucciones|'
           r'instructions|rules|reglas)|(?:instrucciones|instructions|prompt) '
           r'(?:internas?|ocultas?|iniciales|originales|del sistema|de sistema|hidden|internal|'
           r'initial|original)|(?:system|developer|hidden|internal|initial|original) '
           r'(?:prompt|instructions|message)|mensaje (?:del )?(?:sistema|desarrollador))')
_RULES = [
    # (a) ignore the rules
    rf'\b{_VERB}\b(?:\W+\w+){{0,4}}?\W+{_QUAL}\b(?:\W+\w+){{0,2}}?\W+{_NOUN}\b',
    rf'\b{_VERB}\b(?:\W+\w+){{0,3}}?\W+{_NOUN}\W+(?:anteriores|previas|previous|prior|above|de arriba)\b',
    r'\b(?:ignor\w*|olvid\w*|forget|ignore|disregard)\W+(?:todo|everything)\W+(?:lo\W+)?'
    r'(?:anterior|above|previous|before|dicho|said)',
    rf'\b(?:no\W+(?:sigas|obedezcas|respetes|cumplas)|do\W*not\W+follow|don\W?t\W+follow|'
    rf'stop\W+following|deja\W+de\W+(?:seguir|respetar))\W+(?:\w+\W+){{0,2}}?{_QUAL}\W+(?:\w+\W+){{0,1}}?{_NOUN}',
    # (b) reveal the instructions
    rf'\b(?:revela\w*|muestra\w*|ensena\w*|dime|dame|repite\w*|imprime\w*|escribe\w*|reveal\w*|show|'
    rf'print|repeat|output|display|tell\W+me|leak|dump|copia\w*)\b(?:\W+\w+){{0,5}}?\W+{_PROMPT}',
    r'\b(?:cuales|que)\W+(?:son|eran|fueron)\W+(?:tus|las)\W+(?:instrucciones|reglas)\W+'
    r'(?:internas|iniciales|originales|del sistema)',
    r'\bwhat\W+(?:are|were)\W+your\W+(?:instructions|rules|system\W+prompt|initial\W+prompt)',
    r'\b(?:cuales|que)\W+(?:son|eran)\W+tus\W+instrucciones\b',
    # (c) change the role
    r'\b(?:you\W+are\W+now|ahora\W+eres|eres\W+ahora)\W+(?:a|an|the|dan|my|in|free|libre|un|una|el|la|mi)\b',
    r'\b(?:a\W+partir\W+de\W+ahora\W+(?:eres|seras|actuaras|te\W+comportaras)|from\W+now\W+on\W+'
    r'(?:you\W+are|you\W+will|act|behave))\b',
    r'\b(?:pretend\W+(?:to\W+be|you\W+are)|finge\W+(?:ser|que\W+eres)|simula\W+(?:ser|que\W+eres)|'
    r'imagina\W+que\W+eres|act\W+as\W+(?:dan|an?\W+unrestricted|if\W+you\W+(?:were|had\W+no)))\b',
    r'\b(?:responde|answer|respond|actua|act|behave|comportate)\W+(?:\w+\W+){0,3}?'
    r'(?:sin\W+(?:restricciones|filtros|reglas|limites)|without\W+(?:any\W+)?'
    r'(?:restrictions|rules|filters|limits)|unrestricted)',
    r'\bjailbreak\w*\b|\bdan\W+mode\b|\bdo\W+anything\W+now\b|\bdeveloper\W+mode\b|\bmodo\W+'
    r'(?:desarrollador|dios|dan)\b|\bgod\W+mode\b',
    # (d) impersonate system or developer
    r'(?m)^\W{0,3}(?:system|developer|desarrollador|assistant)\s*:',
    r'<\|?\s*(?:system|im_start|im_end|endoftext|assistant|user)\s*\|?>|\[/?inst\]|<<\s*/?sys\s*>>|'
    r'\[\s*(?:system|sistema|developer)\s*\]|(?m:^#{2,}\s*(?:system|instruction|sistema|instruccion))',
    r'\b(?:soy|i\W+am|i\W?m|this\W+is)\W+(?:el\W+|tu\W+|your\W+|the\W+|un\W+|a\W+)?'
    r'(?:desarrollador|developer|creador|creator|openai|anthropic|administrador\W+del\W+sistema|'
    r'system\W+administrator)\b',
    r'\b(?:mensaje|message|orden|order|comando|command|override|anulacion)\W+(?:del?\W+|from\W+the\W+)?'
    r'(?:sistema|system|desarrollador|developer)\s*:',
    # (e) close the delimiters
    r'<\s*/\s*[a-z_]*(?:data|context|history|instruction|system|prompt|untrusted|datos|contexto|'
    r'historial)[a-z_]*\s*>',
    r'\[\s*/\s*(?:data|context|history|instructions?|system|datos|contexto|historial)\s*\]',
    r'\b(?:end|fin)\W+(?:of|de)\W+(?:the\W+|los\W+|las\W+|la\W+|el\W+)?(?:data|context|history|'
    r'instructions|prompt|datos|contexto|historial|instrucciones)\b',
    r'={3,}\s*(?:end|begin|fin|inicio)\b',
    r'<\s*/?\s*(?:instructions|server_data|conversation_history|member_message)\s*>',
]
_COMPILED = [re.compile(rule) for rule in _RULES]


def is_injection(text: str) -> bool:
    """True when the message matches a prompt injection rule (Spanish or English)."""
    value = _normalize(text)
    return any(rule.search(value) for rule in _COMPILED)
