import unittest
from robin_collect.analysis import summarize


def row(source, categories, *, time='2026-12-06T12:00:00+00:00', decision='candidate', origin='human_review'):
    return {'source_pseudonym': source, 'collected_at_utc': time,
            'effective_relevance_decision': decision, 'effective_information_categories': categories,
            'category_label_origin': origin, 'effective_source_type': 'unknown'}


class AnalysisTests(unittest.TestCase):
    def test_unique_pages_and_multilabel_percentages(self):
        one=row('one',['emails','passwords'])
        result=summarize([one,dict(one),row('two',['emails']),row('three',[],origin='automatic_hint')])
        self.assertEqual(result['unique_source_pages'],3)
        self.assertEqual(result['reviewed_candidate_pages'],2)
        counts={item['category']:item for item in result['category_frequencies']}
        self.assertEqual(counts['emails']['percentage'],100)
        self.assertEqual(counts['passwords']['percentage'],50)
        pair=next(item for item in result['cooccurrence'] if item['categories']==['emails','passwords'])
        self.assertEqual(pair['pages'],1)
        self.assertEqual(pair['percentage'],50)
        self.assertEqual(result['excluded_pages'],{'categories_not_manually_reviewed':1})

    def test_no_reviewed_pages_is_not_zero_prevalence(self):
        result=summarize([row('one',['emails'],origin='automatic_hint')])
        self.assertEqual(result['status'],'insufficient_reviewed_data')
        self.assertTrue(all(item['percentage'] is None for item in result['category_frequencies']))

    def test_latest_capture_and_conflicting_ties(self):
        result=summarize([row('changed',['emails']),
                          row('changed',['passwords'],time='2026-12-06T13:00:00+00:00',decision='rejected'),
                          row('conflict',['emails']),row('conflict',['passwords']),row('empty',[])])
        self.assertEqual(result['reviewed_candidate_pages'],1)
        self.assertEqual(result['reviewed_pages_with_no_identified_category'],1)
        self.assertEqual(result['excluded_pages'],{'conflicting_latest_versions':1,'rejected':1})

    def test_recaptured_earlier_version_uses_last_time_in_this_run(self):
        first=row('same',['emails'])
        first['last_collected_in_run_at_utc']='2026-12-06T14:00:00+00:00'
        second=row('same',['passwords'],time='2026-12-06T13:00:00+00:00')
        result=summarize([first,second])
        counts={item['category']:item['pages'] for item in result['category_frequencies']}
        self.assertEqual(counts['emails'],1)
        self.assertEqual(counts['passwords'],0)


if __name__=='__main__':unittest.main()
