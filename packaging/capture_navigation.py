import gi,subprocess
from pathlib import Path
from screenshots import _art,_epub,_pump
gi.require_version("Gtk","4.0")
gi.require_version("Adw","1")
from gi.repository import Adw,Gio,GLib,Gtk
Adw.init()
from malferma_libro.app import ReaderApplication,ReaderWindow
from malferma_libro.books import load_book
from malferma_libro.storage import Library
p=Path("shots/Маяк.epub").resolve()
chap=[]
for title,first in [
("У пристани","Утром город ещё спал. На пристани пахло смолой и мокрым деревом. У дальней сваи покачивалась лодка с синим парусом."),
("Старый причал","Доски причала скрипели под ногами. Я остановился на самом краю и прислушался к мерным ударам волн."),
("На острове","К полудню туман рассеялся. За полосой сосен показалась белая башня. От берега к ней вела узкая тропа."),
("Свет маяка","Смотритель отворил тяжёлую дверь. За ней начиналась винтовая лестница, а с верхней площадки был виден весь залив.")]:
 body=f'<h1>{title}</h1><p>{first}</p>'
 if len(chap)==3:
  body+='<p>В центре фонарной комнаты стояла линза Френеля<a id="fnref-1" href="#fn-1"><sup>[1]</sup></a>. Её стеклянные кольца собирали свет лампы в узкий пучок.</p>'
 body+='<p>Ветер стих. Над водой скользили чайки, и только у самых камней волна рассыпалась белой пеной.</p><p>Я достал из кармана старую карту. Там, где карандашом был обведён крошечный остров, кто-то аккуратно вывел дату и поставил две точки.</p><p>На обороте сохранилась короткая запись. Чернила выцвели, но почерк я узнал сразу.</p><p>«Возвращайся к вечеру. Первый огонь увидишь ещё с берега».</p>'
 if len(chap)==3:
  body+='<p>Я подошёл к окну. Рядом с башней качались сосны, а вдали едва различалась тонкая линия берега. Вечернее солнце скрылось за облаками, и в комнате стало прохладно.</p><p>Смотритель сверил часы и зажёг лампу. Луч медленно пересёк залив.</p><p class="footnote"><a id="fn-1" href="#fnref-1">[1]</a> Линза Френеля состоит из концентрических колец. На маяках её используют, чтобы направлять свет вдаль.</p>'
 chap.append((title,body))
_epub(p,"Маяк","",chap,_art(Path('/tmp/c.png'),cover=True),language='ru')
l=Library()
b=load_book(p)
print([(c.title,c.footnotes) for c in b.chapters])
record=l.import_book(p,b)
l.settings.update(dict(interface_language="ru",theme="light",interface_theme="light",auto_hide_header=False,auto_page_layout=False,pages_per_view=1,font_size=22,reader_width=870,paragraph_indent=23))
l.save()
app=ReaderApplication()
app.set_flags(app.get_flags()|Gio.ApplicationFlags.NON_UNIQUE)
app.register(None)
w=ReaderWindow(app)
w.set_default_size(1100,720)
w.present()
w.maximize()
def pump(t=.65):_pump(GLib,t)
def run(*a):subprocess.run(list(map(str,a)),check=True)
def snap(name):
 pump()
 print(name,w.chapter_index,w.link_past,w.history_button.get_visible(),w.history_button.translate_coordinates(w,0,0))
 run('import','-window','root','shots/'+name+'.png')
pump()
w.show_book(record,b)
pump(1)
w.reader_split.set_show_sidebar(True)
run('xdotool','mousemove',1080,160)
pump(3)
snap('01-toc')
for i in [1,2,3]:
 row=w.toc.get_row_at_index(i)
 if row and getattr(row,'chapter_index',None)==i:w.outline_selected(row)
 if w.chapter_index!=i:w.jump_to_link(i,0)
 pump()
w.reader_split.set_show_sidebar(False)
pump()
run('xdotool','mousemove',60,735)
pump(1)
snap('02-reader')
run('xdotool','mousemove',1080,160)
pump(.3)
d=w.show_navigation_history()
snap('03-history')
d.destroy()
pump()
before=w.link_past[:]
note=b.chapters[3].footnotes[0]
w.toggle_auto_scroll()
print('running',w._auto_scroll_tick)
it=w.reader_iter_at_offset(note.start)
print('note',w.show_footnote_at(it))
snap('04-note')
print('tick after',w._auto_scroll_tick,'preserved',before==w.link_past)

assert w.note_popup is not None and w.link_past==before and w._auto_scroll_tick is not None
pos=w.visible_offset()
pump(1)
print("position",pos,w.visible_offset())
assert w.visible_offset()==pos

w.note_popup.popdown()
w.pause_auto_scroll()
pump()
s=w.reader_element_switches['history']
w.present_preferences(w.general_preferences_page,s)
pump()
sc=s.get_ancestor(Gtk.ScrolledWindow)
if sc:
 a=sc.get_vadjustment()
 y=s.translate_coordinates(sc,0,0)[1]
 a.set_value(a.get_value()+y-250)
pump()
snap('05-settings')
