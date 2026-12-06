"""Analyze a collection CSV with Pandas; no Tor, database, or model needed."""
import argparse
import pandas as pd


def category_counts(frame, include_unreviewed=False):
    # A source can mention several categories; count each category once per page.
    eligible = frame if include_unreviewed else frame.loc[
        frame['included_in_metrics'].astype(str).str.lower().eq('true')]
    eligible = eligible.drop_duplicates('source_id')
    labels = eligible.assign(category=eligible['information_categories'].fillna('').str.split(';')).explode('category')
    labels = labels.loc[labels['category'].ne('')].drop_duplicates(['source_id', 'category'])
    counts = labels.groupby('category')['source_id'].nunique().rename('pages').to_frame()
    counts['percentage'] = (100 * counts['pages'] / len(eligible)).round(1) if len(eligible) else float('nan')
    return counts.sort_values('pages', ascending=False), len(eligible)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv_file')
    parser.add_argument('--include-unreviewed', action='store_true', help='Explore automatic hints; not final research measurements')
    args = parser.parse_args()
    frame = pd.read_csv(args.csv_file, keep_default_na=False)
    print(f'Collected source pages: {frame["source_id"].nunique()}')
    print('\nPage retrieval status:')
    print(frame['page_fetch_status'].value_counts().to_string())
    result, denominator = category_counts(frame, args.include_unreviewed)
    print('\nAUTOMATIC / UNREVIEWED EXPLORATION' if args.include_unreviewed else '\nREVIEWED FINDINGS')
    print(f'Pages in denominator: {denominator}')
    print(result.to_string() if denominator else 'No reviewed candidate pages yet. Review the evidence before reporting frequencies.')
    print('\nPercentages describe this sample; categories can overlap.')


if __name__ == '__main__':
    main()
