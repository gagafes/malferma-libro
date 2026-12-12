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

    def test_session_reuses_search_links_and_expires_results(self):
        root = "https://books.example/opds/"
        feed = opds.parse_catalog(
            b'<feed><link rel="search" href="find?q={searchTerms?}&amp;n={count}&amp;p={startPage?}"/></feed>',
            root)
        result = opds.parse_catalog(b"<feed><entry><title>Kafka</title></entry></feed>", root)
        session = opds.CatalogSession()
        with patch.object(opds, "monotonic", return_value=0) as clock, patch.object(
                opds, "fetch_catalog", side_effect=[feed, result, result, result, feed, result]) as fetch:
            session.load(root, root)
            page, url = session.search(root, "A & Б")
            self.assertEqual(url, root + "find?q=A%20%26%20%D0%91&n=100&p=0")
            self.assertIs(page, result)
            self.assertIs(session.search(root, "A & Б")[0], result)
            self.assertEqual(fetch.call_count, 2)
            session.search(root, "Kafka")
            self.assertEqual(fetch.call_count, 3)
            clock.return_value = 61
            session.search(root, "Kafka")
            self.assertEqual(fetch.call_count, 4)
            session.forget(root)
            session.search(root, "Kafka")
            self.assertEqual(fetch.call_count, 6)

    def test_cancelled_search_never_returns_cached_results(self):
        from malferma_libro.tasks import OperationToken, TaskCancelled

        session = opds.CatalogSession()
        root = "https://books.example/"
        feed = opds.parse_catalog(b'<feed><link rel="search" href="?q={searchTerms}"/></feed>', root)
        with patch.object(opds, "fetch_catalog", return_value=feed) as fetch:
            session.search(root, "Kafka")
            token = OperationToken()
            token.cancel()
            with self.assertRaises(TaskCancelled):
                session.search(root, "Kafka", cancel=token)
            self.assertEqual(fetch.call_count, 2)
