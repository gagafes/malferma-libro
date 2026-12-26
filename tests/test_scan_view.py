import unittest
from malferma_libro.scan_view import (DEFAULT_BOX, normalize_scan, scoped_crop, manual_box,
    scan_box, crop_layout, full_bounds, auto_crop_rgb, half_for_point, next_half)

class ScanViewTests(unittest.TestCase):
    def test_minimum_crop_survives_percentage_round_trip(self):
        for start in range(13, 76):
            end = 1 - (88 - start) / 100
            a = start / 100
            for box in ((a, 0, end, 1), (0, a, 1, end)):
                self.assertEqual(normalize_scan({"all": box})["all"], box)
        for box in ((0, 0, .11999, 1), (0, 0, 1, .11999)):
            self.assertEqual(normalize_scan({"all": box})["all"], DEFAULT_BOX)

    def test_inherited_crop_does_not_consume_page_slots(self):
        odd = (.1, .2, .9, .8)
        settings = normalize_scan({"odd": odd, "brightness": 7,
                                   "pages": {str(i): (.3, .1, .8, .9) for i in range(512)}})
        settings = scoped_crop(settings, "page", 512, (.1, .2, .9, 1 - .2))
        settings = scoped_crop(settings, "page", 513, DEFAULT_BOX)
        self.assertEqual(len(settings["pages"]), 512)
        self.assertEqual(settings["brightness"], 7)
        with self.assertRaises(ValueError):
            scoped_crop(settings, "page", 513, odd)
        settings = scoped_crop(settings, "page", 0, odd)
        self.assertNotIn("0", settings["pages"])
        self.assertEqual(manual_box(settings, 0), odd)

    def test_scopes_and_bounds(self):
        default=normalize_scan(None)
        self.assertEqual(default['mode'],'original')
        all_box=(.1,.1,.9,.9)
        odd=(.2,.1,.9,.9)
        current=(.3,.1,.9,.9)
        a=scoped_crop(default,'all',0,all_box)
        a=scoped_crop(a,'odd',0,odd)
        a=scoped_crop(a,'page',2,current)
        self.assertEqual(manual_box(a,0),odd)
        self.assertEqual(manual_box(a,1),all_box)
        self.assertEqual(manual_box(a,2),current)
        a=scoped_crop(a,'odd',0,all_box)
        self.assertEqual(manual_box(a,2),all_box)
        self.assertEqual(manual_box(normalize_scan({'all':[0,0,float('nan'),1]}),0),DEFAULT_BOX)
        self.assertEqual(len(normalize_scan({'pages':{str(i):all_box for i in range(600)}})['pages']),512)
    def test_split_and_direction(self):
        s=normalize_scan({'mode':'manual','all':[.1,.2,.9,.8],'split':True,'fold':.55})
        self.assertEqual(scan_box(s,0,0),(.1,.2,.55,.8))
        self.assertEqual(scan_box(s,0,1),(.55,.2,.9,.8))
        s['rtl']=True
        self.assertEqual(scan_box(s,0,0),(.55,.2,.9,.8))
        self.assertEqual(half_for_point(s,.2),1)
        self.assertEqual(next_half(2,0,1,5),(2,1))
        self.assertEqual(next_half(2,1,1,5),(3,0))
        self.assertEqual(next_half(2,0,-1,5),(1,1))
        self.assertIsNone(next_half(4,1,1,5))
    def test_layout_and_virtual_original_bounds(self):
        s=normalize_scan({'mode':'manual','all':[.2,.1,.8,.9]})
        for angle in (0,90,180,270):
            p=crop_layout(600,1000,scan_box(s,0,0),fit_width=600,fit_height=None,rotation=angle,zoom=1,device_scale=1)
            self.assertEqual(p.logical_width,600)
            x,y,w,h=full_bounds((0,0,p.logical_width,p.logical_height),p.source_box)
            a,b,c,d=p.source_box
            self.assertAlmostEqual(x+a*w,0)
            self.assertAlmostEqual(y+b*h,0)
            self.assertAlmostEqual((c-a)*w,p.logical_width)
            self.assertAlmostEqual((d-b)*h,p.logical_height)
    def test_safe_auto_crop(self):
        w,h=160,200
        def image(bg,ink,with_text=True):
            raw=bytearray(bytes(bg)*w*h)
            if with_text:
                for y in range(46,156,12):
                    for j in range(y,y+3):
                        for x in range(34,126):
                            i=(j*w+x)*3;raw[i:i+3]=bytes(ink)
            return raw
        for bg,ink in (((250,250,250),(20,20,20)),((10,10,10),(235,235,235))):
            a=auto_crop_rgb(w,h,image(bg,ink))
            self.assertGreater(a[0],.08)
            self.assertLess(a[2],.92)
            self.assertLess(a[1],46/h)
            self.assertGreater(a[3],155/h)
        self.assertEqual(auto_crop_rgb(w,h,image((255,255,255),(0,0,0),False)),DEFAULT_BOX)
        self.assertEqual(auto_crop_rgb(w,h,b''),DEFAULT_BOX)
        # A tiny page number near the edge must not be discarded.
        raw=image((255,255,255),(0,0,0))
        for y in range(188,193):
            for x in range(78,82):
                raw[(y*w+x)*3:(y*w+x)*3+3]=b"\0\0\0"
        self.assertGreater(auto_crop_rgb(w,h,raw)[3],.96)
