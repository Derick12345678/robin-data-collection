"""Contextual category hints for research claims, never breach verification.

Category words alone do not establish exposure. This deterministic, conservative
screen connects categories to a nearby data claim and leaves ambiguous sources
for human review. Returned evidence sentences are transient private source text.
"""
import re

from .taxonomy import has_denial_or_uncertainty, mentioned_categories


CONTEXTS = frozenset({'exposure_claim', 'data_sale', 'related_discussion',
                      'service_offer', 'support_or_setup', 'directory',
                      'uncertain', 'unknown'})
REASONS = frozenset({'information_exposure_claim_unverified',
                     'organizational_exposure_claim_unverified',
                     'claim_denied_or_uncertain', 'generic_advertising',
                     'insufficient_context', 'service_offer_not_data',
                     'support_or_setup_not_exposure'})

_EXPOSURE = re.compile(r'\b(?:breach(?:ed|es)?|leak(?:ed|s|ing)?|expos(?:ed|ure)|stolen|compromised|dump(?:ed|s)?)\b', re.I)
_SALE = re.compile(r'\b(?:for sale|sale|selling|sell|offering|advertis(?:e[ds]?|ing|ements?))\b', re.I)
_RECORD = re.compile(r'\b(?:(?:customer|employee|patient|account|banking|medical|financial)\s+(?:data|records?)|databases?|datasets?|records?|dumps?|documents?|email addresses?|card (?:details|numbers)|credential dumps?)\b', re.I)
_SUBJECT = re.compile(r'\b(?:company|corporate|organization|organizational|database|customer|employee|hospital|university|retail|business)\b', re.I)
_SCHEMA = re.compile(r'\b(?:contains?|includes?|included|consists? of|fields? (?:are|include)|affected (?:data|records?))\b', re.I)
_DISCUSSION = re.compile(r'\b(?:reports?|reportedly|discussion|discuss(?:es|ed|ing)?|researchers?|journalists?|news)\b', re.I)
_SERVICE = re.compile(
    r'\b(?:hackers? for hire|hacking services?|account hack(?:ing)?|hack (?:an? |your )?accounts?|'
    r'(?:email|phone|whatsapp|instagram) (?:account )?hack(?:ing)?|'
    r'password (?:recovery|stealing|stealer|managers?)|keyloggers?|spyware|surveillance|'
    r'remote access (?:trojan|tool)|rat for (?:android|ios)|spy (?:on|whatsapp)|'
    r'(?:breach|leak|password) (?:checker|monitor(?:ing)?|scanner)|penetration testing)\b', re.I)
_SUPPORT = re.compile(
    r'\b(?:contact (?:us|support|the seller)|(?:technical|customer) support|email us|'
    r'send us (?:an? )?(?:e[ -]?mail|message)|you can email|for (?:support|secure communication)|'
    r'reset your password|account settings|generate your (?:own )?.{0,30}key|'
    r'paste (?:the |your )?(?:public and )?private key|pgp public key|'
    r'(?:web|email|onion) hosting|hosting (?:service|support)|support contacts?|'
    r'(?:api[ _-]?keys?|access tokens?|private keys?) for developers)\b', re.I)
_SETUP_ACTION = re.compile(r'\b(?:paste|generate|configure|setup|developers|documentation|support contacts?)\b', re.I)
_CONTACT_BOUNDARY = re.compile(r'\b(?:for support|contact us|contact support|contact the seller|email us|you can email|send us (?:an? )?(?:e[ -]?mail|message)|for secure communication)\b', re.I)
_ADVICE = re.compile(r'\b(?:how to|tutorial|best practices|security advice|prevention|prevent(?:ing)?|protect(?:ing)? against|avoid(?:ing)?|training|leak checker|breach checker)\b', re.I)
_DIRECTORY = re.compile(r'\b(?:director(?:y|ies)|catalog|catalogue|search engine|link index|onion links)\b', re.I)
_UNCERTAIN = re.compile(r'\b(?:alleged|reportedly|suspected|possibly|may have|might have)\b|\b(?:no|not|never)\b[^.!?;]{0,50}\b(?:sell|selling|sale|offer(?:ing)?)\b', re.I)


def _units(text):
    """Keep title separate from prose and split common contact footers away."""
    units = []
    for piece in re.split(r'(?<=[.!?;])\s+|[\r\n]+', text):
        cursor = 0
        for match in _CONTACT_BOUNDARY.finditer(piece):
            if match.start() > cursor:
                before = piece[cursor:match.start()].strip(' ,;:-')
                if before:
                    units.append(before)
            cursor = match.start()
            # The remaining contact clause is a separate unit. Do not let an
            # earlier leak word label the site's own support contact details.
            break
        remainder = piece[cursor:].strip()
        if remainder:
            units.append(remainder)
    return units


def assess_relevance(title, description=''):
    """Return finite context/labels plus transient supporting source sentences.

    A schema sentence may inherit a concrete claim from the title or immediately
    preceding claim. Contact/setup language and tool capabilities never inherit
    that claim. Input is plain text already extracted by the capture boundary.
    """
    if not isinstance(title, str) or not isinstance(description, str):
        raise ValueError('Expected plain source text')
    title_units = _units(title)
    prose_units = _units(description)
    service_title = bool(_SERVICE.search(title))
    labels = set()
    category_sources = set()
    support = []
    claims = []
    denials = []
    sales = []
    discussions = []
    title_anchor = False
    preceding_anchor = -10
    preceding_anchor_is_title = False
    all_units = [(unit, True) for unit in title_units] + [(unit, False) for unit in prose_units]
    for index, (unit, is_title) in enumerate(all_units):
        # All matching is bounded to a sentence/clause, not the complete page.
        cats = mentioned_categories(unit)
        exposure, sale = bool(_EXPOSURE.search(unit)), bool(_SALE.search(unit))
        concrete = bool(_RECORD.search(unit))
        support_only = bool(_SUPPORT.search(unit))
        service = bool(_SERVICE.search(unit))
        advice = bool(_ADVICE.search(unit))
        uncertain = has_denial_or_uncertainty(unit) or bool(_UNCERTAIN.search(unit))
        # A service-branded page can still carry an explicit separate data sale.
        # Selling a tool or offering future theft is not that sale.
        explicit_data = ((sale and (concrete or exposure)) or (exposure and concrete and not service))
        explicit_data = explicit_data and not re.search(r'\b(?:tool|software|capabilit(?:y|ies))\b', unit, re.I)
        # A hosting provider can itself be the subject of a real exposure claim.
        # The product name is weaker than concrete leaked-record evidence; actual
        # contact/setup instructions still do not supply research labels.
        if exposure and concrete and cats and not _CONTACT_BOUNDARY.search(unit) and not _SETUP_ACTION.search(unit):
            support_only = False
        organizational_claim = exposure and bool(_SUBJECT.search(unit))
        direct = ((exposure or sale) and (bool(cats) or concrete)) or organizational_claim
        if support_only or advice or ((service or service_title) and not explicit_data):
            direct = False
        inherited = (not is_title and bool(cats) and bool(_SCHEMA.search(unit))
                     and ((title_anchor and index - preceding_anchor <= 2) or index - preceding_anchor <= 1)
                     and not support_only and not service and not advice)
        if direct:
            claims.append(unit)
            if concrete or organizational_claim:
                preceding_anchor = index
                preceding_anchor_is_title = is_title
                if is_title:
                    title_anchor = True
            if sale:
                sales.append(unit)
            if _DISCUSSION.search(unit):
                discussions.append(unit)
        if direct or inherited:
            labels.update(cats)
            if cats:
                support.append(unit)
                category_sources.add('title' if is_title else 'description')
                if inherited and preceding_anchor_is_title:
                    category_sources.add('title')
            if uncertain:
                denials.append(unit)
        elif uncertain and exposure and (cats or concrete or claims):
            # A denial following a title claim qualifies that claim even when it
            # does not repeat the title's exact category words.
            denials.append(unit)

    evidence = list(dict.fromkeys([*denials, *claims, *support]))[:8]
    if claims:
        context = 'uncertain' if denials else 'related_discussion' if discussions else 'data_sale' if sales else 'exposure_claim'
        reason = 'claim_denied_or_uncertain' if denials else 'organizational_exposure_claim_unverified' if any(_SUBJECT.search(unit) for unit in claims) else 'information_exposure_claim_unverified'
        decision = 'needs_review' if denials else 'candidate'
    else:
        text = title + '\n' + description
        if service_title or _SERVICE.search(text):
            context, decision, reason = 'service_offer', 'rejected', 'service_offer_not_data'
        elif _SUPPORT.search(text):
            context, decision, reason = 'support_or_setup', 'rejected', 'support_or_setup_not_exposure'
        elif _DIRECTORY.search(text):
            context, decision, reason = 'directory', 'rejected', 'generic_advertising'
        else:
            context, decision, reason = 'unknown', 'needs_review', 'insufficient_context'
    return {'context': context, 'information_categories': sorted(labels),
            'decision': decision, 'reason': reason, 'evidence_sentences': evidence,
            'category_evidence_sources': sorted(category_sources)}
