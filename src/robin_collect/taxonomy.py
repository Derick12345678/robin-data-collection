"""Finite research labels and conservative keyword hints, not breach verification."""
import re


INFORMATION_CATEGORIES = (
    'emails', 'passwords', 'payment_cards', 'banking', 'government_ids',
    'health_records', 'contact_details', 'corporate_documents', 'source_code',
    'api_secrets', 'browsing_activity', 'location_data',
)
SOURCE_TYPES = (
    'unknown', 'forum_post', 'marketplace_listing', 'leak_site_announcement',
    'related_discussion',
)
CONFIDENCE_LEVELS = ('unknown', 'low', 'medium', 'high')

# Match descriptions of information, not actual exposed values. A match means
# that a category is mentioned; it says nothing about authenticity or possession.
_PATTERNS = {
    'emails': r'\b(?:e[ -]?mails?|e[ -]?mail addresses?)\b',
    'passwords': r'\b(?:passwords?|passwds?|login credentials?|account credentials?|credential dumps?)\b',
    'payment_cards': r'\b(?:(?:credit|debit|payment|bank) cards?|card details|card numbers?|cvv|cvv2)\b',
    'banking': r'\b(?:bank accounts?|banking (?:data|records?|details)|financial records?|iban|routing numbers?)\b',
    'government_ids': r'\b(?:passports?|identity documents?|national (?:identification|ids?)|government ids?|social security(?: numbers?)?|ssns?|driver[\x27’]?s? licen[cs]es?)\b',
    'health_records': r'\b(?:(?:patient|medical|health|healthcare|clinical) (?:records?|data|information)|ehr|emr)\b',
    'contact_details': r'\b(?:phone numbers?|telephone numbers?|home addresses?|residential addresses?|contact (?:details|information)|mailing addresses?)\b',
    'corporate_documents': r'\b(?:(?:internal|confidential|company|corporate|business) documents?|employee records?|trade secrets?|internal communications?)\b',
    'source_code': r'\b(?:source[ -]code|software repositor(?:y|ies)|proprietary code|code repositor(?:y|ies))\b',
    'api_secrets': r'\b(?:api[ _-]?keys?|access tokens?|session (?:tokens?|cookies)|cloud credentials?|private keys?)\b',
    'browsing_activity': r'\b(?:(?:browsing|browser|search|web) histor(?:y|ies))\b',
    'location_data': r'\b(?:location (?:data|histor(?:y|ies)|records?)|geolocation(?: data)?|gps(?: records?|data)?)\b',
}
_COMPILED = {name: re.compile(pattern, re.I) for name, pattern in _PATTERNS.items()}


def validate_categories(value):
    """Return canonical labels; None and strings are not category lists."""
    if not isinstance(value, list) or any(
        not isinstance(item, str) or item not in INFORMATION_CATEGORIES for item in value
    ):
        raise ValueError('Invalid information categories')
    return sorted(set(value))


def mentioned_categories(text):
    """Find every explicitly mentioned category without retaining source text."""
    if not isinstance(text, str):
        raise ValueError('Expected source text')
    return sorted(name for name, pattern in _COMPILED.items() if pattern.search(text))


def has_denial_or_uncertainty(text):
    """Route obvious denial/uncertainty wording to review instead of acceptance."""
    return bool(re.search(
        r'\b(?:den(?:y|ies|ied|ying)|unconfirmed|unsubstantiated|rumou?rs?|hoax|fabricated)\b'
        r'|\b(?:no|not|never)\b[^.!?;]{0,45}\b(?:breach(?:ed)?|leak(?:ed)?|stolen|exposed)\b'
        r'|\b(?:breach|leak|data theft)\b[^.!?;]{0,30}\b(?:false|fake)\b',
        text, re.I,
    ))
