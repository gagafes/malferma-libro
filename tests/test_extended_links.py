import unittest,tempfile
from pathlib import Path
from malferma_libro.djvu_links import parse_links
from malferma_libro.pdf import PdfDocument
from malferma_libro.document_links import link_at_point

def actions_pdf(p):
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 400] /Annots [5 0 R 6 0 R 7 0 R] >>',b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 400] >>',b'<< /Type /Annot /Subtype /Link /Rect [20 200 80 220] /A << /S /Named /N /NextPage >> >>',b'<< /Type /Annot /Subtype /Link /Rect [100 200 180 220] /Dest [4 0 R /Fit] >>',b'<< /Type /Annot /Subtype /Link /Rect [100 100 180 120] /A << /S /Named /N /Print >> >>']
    data=bytearray(b'%PDF-1.4\n'); offsets=[]
    for i,o in enumerate(objects,1):
        offsets.append(len(data));data.extend(f'{i} 0 obj\n'.encode()+o+b'\nendobj\n')
    tail=len(data);data.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
    data.extend(b''.join(f'{n:010d} 00000 n \n'.encode() for n in offsets));data.extend(f'trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{tail}\n%%EOF\n'.encode());p.write_bytes(data)
    return p

class ExtendedLinksTests(unittest.TestCase):
    def test_native_named_action_only_safe(self):
        with tempfile.TemporaryDirectory() as d:
            doc=PdfDocument(actions_pdf(Path(d)/'actions.pdf'))
            links=doc.page_links(0)
            self.assertEqual(len(links),2)
            self.assertTrue(all(x.page==1 for x in links))
    def test_djvu_query_line_and_restricted_actions(self):
        data=b'(maparea "#2" "numeric" (rect 0 0 30 30))(maparea "?page=2" "query" (rect 40 0 30 30))(maparea "#2" "line" (line 0 50 50 70))(maparea "?page=2&url=https://evil.example" "" (rect 80 0 20 20))'
        links=parse_links(data,0,2,(100,100),lambda _:None)
        self.assertEqual(len(links),3)
        self.assertTrue(all(x.page==1 for x in links))
        self.assertIsNotNone(link_at_point(links,25,40,(0,0,100,100),0))
        self.assertIsNone(link_at_point(links,5,30,(0,0,100,100),0))

    def test_native_djvu_title_and_query(self):
        import shutil, subprocess
        from malferma_libro.djvu import DjvuDocument
        if not all(shutil.which(x) for x in ("c44","djvm","djvused")):
            self.skipTest("DjVuLibre tools are not installed")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            ppm=root/"page.ppm"
            ppm.write_bytes(b"P6\n100 100\n255\n"+b"\xff"*30000)
            pages=[root/f"page{i}.djvu" for i in range(2)]
            for p in pages:
                subprocess.run(["c44",str(ppm),str(p)],check=True)
            book=root/"book.djvu"
            subprocess.run(["djvm","-c",str(book),*map(str,pages)],check=True)
            ann=root/"links.ant"
            ann.write_text('(maparea "#Target" "title" (rect 0 0 20 20))(maparea "?page=2" "query" (rect 20 0 20 20))')
            subprocess.run(["djvused",str(book),"-s","-e",f"select 1; set-ant {ann}; select 2; set-page-title Target"],check=True)
            doc=DjvuDocument(book)
            links=doc.page_links(0)
            self.assertEqual(len(links),2)
            self.assertTrue(all(x.page==1 for x in links))
