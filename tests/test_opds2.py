"""Public OPDS 2.0 JSON feeds use the existing bounded OPDS transport."""

import json
import unittest
from unittest.mock import patch

from malferma_libro import opds
from malferma_libro.tasks import OperationToken, TaskCancelled
from test_opds import FakeResponse


ROOT = "https://books.example.org/catalog/v2"
FEED = "application/opds+json"
EPUB = "application/epub+zip"


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


class PublicOPDS2Tests(unittest.TestCase):
    def test_browse_groups_and_open_safe_direct_downloads(self):
        data = {
            "metadata": {"title": {"en": "Public books"}},
            "links": [{"rel": ["next"], "href": "?page=2", "type": FEED}],
            "navigation": [
                {"title": "New", "href": "new", "type": FEED},
                {"title": "Website", "href": "/home", "type": "text/html"},
                {"title": "Local file", "href": "file:///etc/hosts", "type": FEED},
            ],
            "groups": [{"publications": [{
                "metadata": {
                    "title": "The Story", "author": ["Alice", {"name": {"en": "Bob"}}],
                    "description": "<p>Public <b>story</b>.</p><script>hidden</script>",
                },
                "links": [
                    {"rel": ["alternate", "download"], "type": EPUB, "href": "../books/ä.epub"},
                    {"rel": "http://opds-spec.org/acquisition/open-access",
                     "type": "application/pdf", "href": "/the-story.pdf"},
                    {"rel": "download", "type": EPUB, "href": "../books/ä.epub"},
                    {"rel": "buy", "type": EPUB, "href": "/store"},
                    {"rel": "borrow", "type": EPUB, "href": "/borrow"},
                    {"rel": "acquisition", "type": EPUB, "href": "/license",
                     "properties": {"indirectAcquisition": [{"type": EPUB}]}},
                    {"rel": "download", "type": EPUB, "href": "https://user:pwd@example.org/book.epub"},
                ],
                "images": [
                    {"href": "/vector", "type": "image/svg+xml"},
                    {"href": "/poster", "type": "image/jpeg", "width": 600},
                    {"href": "/thumbnail", "type": "image/png", "width": 90},
                ],
            }]}],
        }
        page = opds.parse_catalog(encode(data), ROOT)
        self.assertEqual(page.title, "Public books")
        self.assertEqual(page.next_url, ROOT + "?page=2")
        self.assertEqual([entry.title for entry in page.entries], ["New", "The Story"])
        self.assertEqual(page.entries[0].catalog_url, "https://books.example.org/catalog/new")
        book = page.entries[1]
        self.assertEqual(book.author, "Alice, Bob")
        self.assertEqual(book.summary, "Public story.")
        self.assertEqual(book.cover_url, "https://books.example.org/thumbnail")
        self.assertEqual(book.downloads, [
            opds.Acquisition("https://books.example.org/books/%C3%A4.epub", EPUB, "EPUB"),
            opds.Acquisition("https://books.example.org/the-story.pdf", "application/pdf", "PDF"),
        ])

    def test_search_templates_use_final_feed_url_and_preserve_encoded_query(self):
        root = {"metadata": {"title": "Index"}, "links": [
            {"rel": ["search"], "href": "find?sort=title{&query,title,author}",
             "type": FEED, "templated": True},
        ], "navigation": []}
        result = {"metadata": {"title": "Results"}, "publications": [
            {"metadata": {"title": "A story"}, "links": [{"rel": "download", "href": "a.epub", "type": EPUB}]},
        ], "links": [{"rel": "next", "href": "next?page=2", "type": FEED}]}
        destination = "https://books.example.org/redirect/find?sort=title&query=%D1%8F%20%2B%26%2F"
        next_url = "https://books.example.org/redirect/next?page=2"
        request_urls = []

        def response(request, **_kwargs):
            request_urls.append(request.full_url)
            self.assertIn(FEED, request.get_header("Accept"))
            pages = {ROOT: (root, "https://books.example.org/redirect/inventory"),
                     destination: (result, destination), next_url: (result, next_url)}
            value, final_url = pages[request.full_url]
            return FakeResponse(encode(value), url=final_url, content_type=FEED)

        with patch.object(opds, "fetch_response", side_effect=response):
            session = opds.CatalogSession()
            page, url = session.search(ROOT, "я +&/")
            self.assertEqual(url, destination)
            self.assertEqual(page.entries[0].downloads[0].url, "https://books.example.org/redirect/a.epub")
            self.assertEqual(page.next_url, next_url)
            self.assertEqual(session.load(ROOT, page.next_url).title, "Results")
            self.assertIs(session.search(ROOT, "я +&/")[0], page)
        self.assertEqual(request_urls, [ROOT, destination, next_url])

    def test_only_keyword_templates_and_safe_catalogue_shapes_are_accepted(self):
        feed = {"metadata": {}, "links": [
            {"rel": "search", "href": "file:///tmp/search{?query}", "type": FEED, "templated": True},
            {"rel": "search", "href": "https://{query}.example/search", "type": FEED, "templated": True},
            {"rel": "search", "href": "invalid/{required}{?query}", "type": FEED, "templated": True},
            {"rel": "search", "href": "search{?query,title}", "type": FEED, "templated": True},
        ], "publications": []}
        self.assertEqual(opds.parse_catalog(encode(feed), ROOT).search_url,
                         "https://books.example.org/catalog/search?query={searchTerms}")
        for bad in (b"{}", b'{"ok": true}', b'{"publications": null}', b'{"metadata": {NaN}}'):
            with self.subTest(bad=bad), self.assertRaises(opds.OPDSError):
                opds.parse_catalog(bad, ROOT)

    def test_json_limits_and_cancellation(self):
        nested = b'{"publications":' + b"[" * 150 + b"]" * 150 + b"}"
        with self.assertRaises(opds.OPDSError):
            opds.parse_catalog(nested, ROOT)
        with patch.object(opds, "MAX_CATALOG_ENTRIES", 1), self.assertRaises(opds.OPDSError):
            opds.parse_catalog(b'{"publications":[{},{}]}', ROOT)
        with patch.object(opds, "MAX_CATALOG_REFERENCES", 1), self.assertRaises(opds.OPDSError):
            opds.parse_catalog(encode({"navigation": [{"href": "/1"}, {"href": "/2"}]}), ROOT)
        token = OperationToken()
        token.cancel()
        with self.assertRaises(TaskCancelled):
            opds.parse_catalog(b'{"navigation":[]}', ROOT, cancel=token)
