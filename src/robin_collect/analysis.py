"""Descriptive page-level statistics using manually reviewed category labels."""
from collections import Counter, defaultdict
from datetime import datetime
from itertools import combinations

from .taxonomy import INFORMATION_CATEGORIES, SOURCE_TYPES, validate_categories


def summarize(records):
    """One latest observation per URL; tied conflicting versions remain unresolved."""
    by_source = defaultdict(list)
    for record in records:
        by_source[record['source_pseudonym']].append(record)
    eligible = []
    exclusions = Counter()
    def captured_at(row):
        return datetime.fromisoformat(row.get('last_collected_in_run_at_utc', row['collected_at_utc']))
    for versions in by_source.values():
        latest = max(captured_at(row) for row in versions)
        latest_rows = [row for row in versions if captured_at(row) == latest]
        signatures = {
            (row['effective_relevance_decision'],
             tuple(validate_categories(row['effective_information_categories'])),
             row['category_label_origin'], row['effective_source_type'])
            for row in latest_rows
        }
        if len(signatures) != 1:
            exclusions['conflicting_latest_versions'] += 1
            continue
        row = latest_rows[0]
        if row['effective_relevance_decision'] != 'candidate':
            exclusions[row['effective_relevance_decision']] += 1
        elif row['category_label_origin'] != 'human_review':
            exclusions['categories_not_manually_reviewed'] += 1
        else:
            eligible.append(row)
    count = len(eligible)
    categories = Counter(label for row in eligible for label in set(row['effective_information_categories']))
    pairs = Counter(pair for row in eligible for pair in combinations(sorted(set(row['effective_information_categories'])), 2))
    source_types = Counter(row['effective_source_type'] for row in eligible)

    def percentage(value):
        return round(100 * value / count, 2) if count else None

    return {
        'status': 'ready' if count else 'insufficient_reviewed_data',
        'unit': 'unique_source_page',
        'selection': 'Latest captured observation per source URL; conflicting ties excluded. Only candidate pages with human-reviewed information categories are measured.',
        'observations_in_run': len(records), 'unique_source_pages': len(by_source),
        'reviewed_candidate_pages': count,
        'reviewed_pages_with_no_identified_category': sum(not row['effective_information_categories'] for row in eligible),
        'excluded_pages': dict(sorted(exclusions.items())),
        'category_frequencies': [
            {'category': category, 'pages': categories[category], 'percentage': percentage(categories[category])}
            for category in INFORMATION_CATEGORIES
        ],
        'cooccurrence': [
            {'categories': list(pair), 'pages': pairs[pair], 'percentage': percentage(pairs[pair])}
            for pair in combinations(sorted(INFORMATION_CATEGORIES), 2)
        ],
        'source_types': [
            {'source_type': kind, 'pages': source_types[kind], 'percentage': percentage(source_types[kind])}
            for kind in SOURCE_TYPES
        ],
        'limitations': [
            'Measures mentions or advertisements in this sampled corpus, not confirmed breaches or stolen-record counts.',
            'Search-engine coverage and query selection limit representativeness.',
            'A page may mention multiple categories; percentages need not sum to 100.',
            'Unknown source type is retained. Zero reviewed pages produces null percentages, not evidence of absence.',
        ],
    }
