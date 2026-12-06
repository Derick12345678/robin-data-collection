"""Synthetic HTML only: preserve prose structure without exposing sample blocks."""
import unittest

from robin_collect.evidence import DescriptionParser
from robin_collect.relevance import assess_relevance


def description(html):
    parser = DescriptionParser()
    parser.feed(html)
    parser.close()
    return '\n'.join(part.strip() for part in ''.join(parser.parts).splitlines()
                     if part.strip())


class DescriptionParserTests(unittest.TestCase):
    def test_inline_markup_preserves_claim_sentence(self):
        for tag in ['strong', 'em', 'a', 'span']:
            with self.subTest(tag=tag):
                text = description(f'<p>Customer emails and <{tag}>passwords</{tag}> were leaked.</p>')
                self.assertEqual(text, 'Customer emails and passwords were leaked.')
                result = assess_relevance('Listing', text)
                self.assertEqual(result['information_categories'], ['emails', 'passwords'])

    def test_html_indentation_does_not_split_a_claim(self):
        text = description('<p>Customer emails and\n  <strong>passwords</strong>\n were leaked.</p>')
        self.assertEqual(' '.join(text.split()), 'Customer emails and passwords were leaked.')
        self.assertNotIn('\n', text)
        self.assertEqual(assess_relevance('Listing', text)['information_categories'],
                         ['emails', 'passwords'])

    def test_inline_denial_keeps_the_claim_under_review(self):
        text = description('<p>Customer emails and passwords were <strong>not</strong> leaked.</p>')
        result = assess_relevance('Listing', text)
        self.assertIn('not leaked', text)
        self.assertEqual(result['decision'], 'needs_review')
        self.assertEqual(result['reason'], 'claim_denied_or_uncertain')

    def test_linked_claim_anchor_still_supports_next_schema_sentence(self):
        text = description('<p>Selling <a href="/listing">customer database</a>. '
                           'It contains email addresses and passwords.</p>')
        self.assertEqual(assess_relevance('Listing', text)['information_categories'],
                         ['emails', 'passwords'])

    def test_paragraphs_and_line_breaks_remain_separate(self):
        text = description('<h4>Announcement</h4><p>First paragraph.<br>Second line.</p>'
                           '<section>Separate section.</section>')
        self.assertEqual(text.splitlines(), ['Announcement', 'First paragraph.',
                                             'Second line.', 'Separate section.'])

    def test_nested_exclusions_do_not_expose_outer_remainder(self):
        for tag in ['table', 'nav', 'template']:
            with self.subTest(tag=tag):
                text = description(f'<{tag}>OUTER_BEFORE<{tag}>INNER_HIDDEN</{tag}>'
                                   f'OUTER_AFTER</{tag}><p>Public description.</p>')
                self.assertEqual(text, 'Public description.')

    def test_all_excluded_blocks_remain_excluded(self):
        for tag in sorted(DescriptionParser.SKIP):
            with self.subTest(tag=tag):
                self.assertEqual(description(f'<{tag}>HIDDEN_CONTENT</{tag}><p>Public prose.</p>'),
                                 'Public prose.')

    def test_excluded_content_does_not_join_neighboring_words(self):
        text = description('<p>pass<code>HIDDEN_SAMPLE</code>words</p>')
        self.assertEqual(text.splitlines(), ['pass', 'words'])
        self.assertNotIn('passwords', text)

    def test_self_closing_exclusion_does_not_hide_remaining_prose(self):
        for tag in ['code', 'table', 'form']:
            with self.subTest(tag=tag):
                self.assertEqual(description(f'<{tag}/><p>Public prose.</p>'), 'Public prose.')


if __name__ == '__main__':
    unittest.main()
