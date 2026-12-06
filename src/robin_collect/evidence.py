"""Bounded direct-page evidence. Raw bodies never leave the disposable container."""
from html.parser import HTMLParser
import re
import time
from urllib.parse import urlsplit, unquote

from .normalize import normalize_text, normalize_url
from .sanitize import RULES
from .taxonomy import mentioned_categories

FETCH_STATUSES = {'not_attempted', 'fetched', 'empty', 'blocked_url', 'redirect_blocked',
                  'http_error', 'unsupported_content', 'fetch_failed', 'budget_exhausted',
                  'deadline_exhausted'}
MAX_EXCERPT = 1200


def allowed_page_url(url):
    """Only direct v3 onion HTTP(S) pages; never local services or data downloads."""
    try:
        parts = urlsplit(url)
        path = unquote(parts.path).lower()
        return (parts.scheme in {'http', 'https'} and not parts.username and not parts.password
                and bool(re.fullmatch(r'[a-z2-7]{56}\.onion', parts.hostname or ''))
                and parts.port in {None, 80, 443}
                and not any(ord(c) < 32 or ord(c) == 127 for c in url)
                and not re.search(r'\.(?:zip|rar|7z|gz|tar|csv|tsv|sql|db|sqlite|json|txt|pdf|docx?|xlsx?|exe|bin|png|jpe?g)(?:/|$)', path)
                and not re.search(r'(?:^|[/_?&=.-])(?:download|attachment|dump|sample)(?:s|[/_?&=.-]|$)', path + '?' + unquote(parts.query).lower()))
    except (ValueError, TypeError):
        return False


class DescriptionParser(HTMLParser):
    """Keep prose, omitting scripts, navigation, forms, tables and sample blocks."""
    SKIP = {'script', 'style', 'noscript', 'nav', 'header', 'footer', 'form', 'table', 'pre', 'code', 'template'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.stack.append(tag)
        if tag in {'p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'article'} and not self.stack:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in self.stack:
            self.stack = self.stack[:self.stack.index(tag)]
        if not self.stack:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.stack:
            self.parts.append(data)


def redact_excerpt(text, entities=None, limit=MAX_EXCERPT):
    """Redact already-extracted plain text without interpreting it as HTML again.

    Observation capture parses source HTML before calling this function. Parsing
    here as well would repeatedly decode entity-like text during validation and
    make the collector reject its own output. This is still best-effort private
    review text, not a guarantee of anonymization.
    """
    text = normalize_text(text)
    for name, pattern in RULES:
        text = pattern.sub(f'[{name.upper()}_REDACTED]', text)
    for canonical, aliases in (entities or {}).items():
        for name in [canonical, *aliases]:
            text = re.sub(r'(?<!\w)' + re.escape(name) + r'(?!\w)', '[ENTITY_REDACTED]', text, flags=re.I)
    text = re.sub(r'https?://\S+|\b\S+\.onion\S*', '[URL_REDACTED]', text, flags=re.I)
    text = re.sub(r'\b\d{1,6}\s+(?:[A-Za-z]+\s+){1,4}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr)\b', '[ADDRESS_REDACTED]', text, flags=re.I)
    text = re.sub(r'\b(?:name|username|user|handle|address|ssn|iban|account|passport)\s*[:=]\s*[^;\n,]+', '[IDENTIFIER_REDACTED]', text, flags=re.I)
    text = re.sub(r'\b[A-Za-z0-9_+/=-]{24,}\b', '[IDENTIFIER_REDACTED]', text)
    text = re.sub(r'\b\d{4,}\b', '[NUMBER_REDACTED]', text)
    # Truncation can land on a space. Canonicalize the retained value, not only
    # the full source, so a second validation pass does not change it.
    return normalize_text(text)[:limit].rstrip()


def excerpt(text, entities=None):
    # Prefer sentences mentioning categories, keeping some surrounding prose.
    parts = [p.strip() for p in re.split(r'(?<=[.!?])\s+|[\r\n]+', text) if p.strip()]
    relevant = [p for p in parts if mentioned_categories(p)]
    return redact_excerpt(' '.join((relevant or parts)[:4]), entities)


def source_hint(text):
    patterns = (
        ('forum_post', r'\b(?:thread|replies|posted by|forum)\b'),
        ('marketplace_listing', r'\b(?:for sale|selling|price|marketplace|buy now)\b'),
        ('leak_site_announcement', r'\b(?:leak announcement|victim list|ransomware|data release)\b'),
        ('related_discussion', r'\b(?:discussion|reportedly|news report|researchers)\b'),
    )
    hints = [label for label, pattern in patterns if re.search(pattern, text, re.I)]
    return hints[0] if len(hints) == 1 else 'unknown'


def fetch_description(url, limits, deadline, *, session_factory=None):
    """Stream a size-limited response through SOCKS with remote DNS, no redirects."""
    if not allowed_page_url(url):
        return {'status': 'blocked_url', 'text': '', 'truncated': False}
    remaining = deadline - time.monotonic()
    if remaining <= 1:
        return {'status': 'deadline_exhausted', 'text': '', 'truncated': False}
    if session_factory is None:
        import requests
        session_factory = requests.Session
    try:
        with session_factory() as session:
            session.trust_env = False
            session.proxies = {'http': 'socks5h://127.0.0.1:9050', 'https': 'socks5h://127.0.0.1:9050'}
            with session.get(normalize_url(url), stream=True, allow_redirects=False,
                             timeout=(min(8, remaining), min(8, remaining)),
                             headers={'Accept': 'text/html,text/plain', 'User-Agent': 'ResearchCollector/0.3'}) as response:
                if 300 <= response.status_code < 400:
                    return {'status': 'redirect_blocked', 'text': '', 'truncated': False}
                if response.status_code != 200:
                    return {'status': 'http_error', 'text': '', 'truncated': False}
                content_type = response.headers.get('Content-Type', '').split(';')[0].strip().lower()
                if content_type not in {'text/html', 'text/plain', 'application/xhtml+xml'} or response.headers.get('Content-Disposition'):
                    return {'status': 'unsupported_content', 'text': '', 'truncated': False}
                body = bytearray()
                truncated = False
                for chunk in response.iter_content(chunk_size=4096):
                    if time.monotonic() >= deadline:
                        return {'status': 'deadline_exhausted', 'text': '', 'truncated': False}
                    left = limits['page_text_bytes'] - len(body)
                    body.extend(chunk[:left])
                    if len(body) >= limits['page_text_bytes']:
                        truncated = True
                        break
                # UTF-8 with replacement avoids arbitrary codecs selected by a source.
                decoded = body.decode('utf-8', errors='replace')
                if content_type != 'text/plain':
                    parser = DescriptionParser()
                    parser.feed(decoded)
                    decoded = '\n'.join(p.strip() for p in ''.join(parser.parts).splitlines() if p.strip())
                truncated = truncated or len(decoded) > limits['page_characters']
                text = decoded[:limits['page_characters']]
                return {'status': 'fetched' if text.strip() else 'empty', 'text': text, 'truncated': truncated}
    except Exception:
        # Exception strings may contain source URLs, identifiers or response text.
        return {'status': 'fetch_failed', 'text': '', 'truncated': False}


def capture_with_evidence(rows, query_id, key, start, entities, lookback, limits,
                          budget, deadline, checkpoint, *, fetcher=fetch_description):
    """Checkpoint search results before fetching so a slow page cannot erase them."""
    from .observations import capture_observations
    working = []
    invalid_sources = 0
    for row in rows:
        if not isinstance(row, dict):
            invalid_sources += 1
            continue
        candidate = {**row, 'evidence_enabled': True}
        records, invalid = capture_observations([candidate], query_id, key, start, entities, lookback)
        if invalid or not records:
            invalid_sources += 1
            continue
        working.append(candidate)
    attempts = 0

    def save():
        records, invalid = capture_observations(working, query_id, key, start, entities, lookback)
        checkpoint({'observations': records, 'invalid_locator_count': invalid_sources + invalid, 'page_fetch_attempts': attempts})

    save()
    for row in working:
        url = row.get('link', '')
        if not allowed_page_url(url):
            row['page_fetch_status'] = 'blocked_url'
        elif row.get('snippet') and mentioned_categories(row.get('title', '') + ' ' + row['snippet']):
            continue
        elif attempts >= budget:
            row['page_fetch_status'] = 'budget_exhausted'
        elif deadline - time.monotonic() <= 1:
            row['page_fetch_status'] = 'deadline_exhausted'
        else:
            attempts += 1
            row['page_fetch_status'] = 'fetch_failed'
            save()  # charge attempted work before dispatch
            result = fetcher(url, limits, min(deadline, time.monotonic() + 15))
            row.update(page_text=result['text'], page_fetch_status=result['status'], evidence_truncated=result['truncated'])
        save()
