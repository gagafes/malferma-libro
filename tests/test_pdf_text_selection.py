import unittest
from malferma_libro.pdf_text_selection import TextLayout
class TextSelectionTests(unittest.TestCase):
 def setUp(self):
  self.text='Hello world\nNext line'
  boxes=[]
  x=.1;y=.1
  for c in self.text:
   if c=='\n':boxes.append(None);x=.1;y=.2;continue
   boxes.append([x,y,x+.02,y+.035]);x+=.02
  self.layout=TextLayout.from_data([self.text,boxes])
 def test_partial_and_multiline(self):
  a=self.layout.caret(.142,.116,800,1000)
  b=self.layout.caret(.145,.215,800,1000)
  self.assertEqual(self.layout.select(a,b)[0],'llo world\nNe')
  self.assertEqual(self.layout.select(b,a),self.layout.select(a,b))
  self.assertEqual(len(self.layout.select(a,b)[1]),2)
 def test_invalid_payload(self):
  self.assertIsNone(TextLayout.from_data(['text',[[0,0,1,1]]]))
  self.assertIsNone(TextLayout.from_data(['x',[[0,0,float('nan'),1]]]))
  self.assertIsNone(TextLayout.from_data(['',[]]))
 def test_rtl(self):
  layout=TextLayout.from_data(['אבג',[[.5,.1,.6,.2],[.4,.1,.5,.2],[.3,.1,.4,.2]]])
  self.assertEqual(layout.caret(.59,.15,1000,1000),0)
  self.assertEqual(layout.caret(.31,.15,1000,1000),3)
  self.assertEqual(layout.select(0,3)[0],'אבג')
if __name__=='__main__':unittest.main()
