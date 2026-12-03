import unittest
from unittest.mock import patch
from malferma_libro import opds

class SearchTests(unittest.TestCase):
    def test_direct_and_description(self):
        for kind, href in [('application/atom+xml', 'find?q={searchTerms}'), ('application/opensearchdescription+xml', 'os.xml')]:
            feed = opds.parse_catalog(f'<feed><link rel="search" type="{kind}" href="{href}"/></feed>'.encode(), 'https://a.example/opds/')
            with patch.object(opds, 'fetch_catalog', side_effect=[feed, feed]) as fetch, patch.object(opds, '_open_url') as request:
                r = request.return_value.__enter__.return_value
                r.geturl.return_value = 'https://a.example/opds/os.xml'
                data = b'<OpenSearchDescription><Url type="application/atom+xml" template="find?q={searchTerms}"/></OpenSearchDescription>'
                with patch.object(opds, '_read_bounded', return_value=data):
                    page, url = opds.search_source('https://a.example/opds/', 'A & Б')
                self.assertEqual(url, 'https://a.example/opds/find?q=A%20%26%20%D0%91')
                self.assertEqual(fetch.call_args.args[0], url)

    def test_no_search(self):
        with patch.object(opds, 'fetch_catalog', return_value=opds.parse_catalog(b'<feed/>', 'https://a.example')):
            with self.assertRaises(opds.OPDSError):
                opds.search_source('https://a.example', 'author')
