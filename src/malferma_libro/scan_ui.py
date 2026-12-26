"""Small fixed-page viewing controls; all coordinates belong to the source sheet."""
from gi.repository import GLib, Gtk

from .live_i18n import localized as _
from .scan_view import (DEFAULT_BOX, ScanAnalysis, normalize_scan, scoped_crop, manual_box,
                        scan_box, checked_box, valid_crop_size, rotated_box, next_half, half_for_point,
                        source_fraction, view_fraction)
from .document_links import picture_bounds, rotate_point
from .regions import fixed_quote_bounds


class ScanViewMixin:
    def build_scan_controls(self):
        from .app import accessible_label, button, translated
        self._scan_settings = normalize_scan(None)
        self._scan_analysis = ScanAnalysis()
        self._scan_half = 0
        self._scan_original = False
        row = Gtk.Box(spacing=6)
        settings = button(_("Scanned books"), self.show_scan_settings)
        settings.set_hexpand(True)
        row.append(settings)
        self.scan_original_button = translated(Gtk.ToggleButton, icon_name="view-restore-symbolic",
                                               tooltip_text=_("Show original page"))
        accessible_label(self.scan_original_button, _("Show original page"))
        self._scan_original_handler = self.scan_original_button.connect("toggled", self.toggle_scan_original)
        row.append(self.scan_original_button)
        return row

    def load_scan_view(self, record):
        self._scan_settings = normalize_scan(record.get("document_scan"))
        self._scan_analysis = ScanAnalysis()
        self._scan_half = record.get("document_scan_half", 0) if self.is_paged() else 0
        self._scan_original = False
        with self.scan_original_button.handler_block(self._scan_original_handler):
            self.scan_original_button.set_active(False)
        with self.document_zoom.handler_block(self.document_zoom_handler):
            self.document_zoom.set_value(self._scan_settings["zoom"] if self.is_paged() else 100)

    def scan_split_active(self):
        return bool(self.is_paged() and self.reading_spread_size() == 1
                    and self._scan_settings["split"] and not self._scan_original)

    def scan_source_box(self):
        slot = self._layout_page_anchor - self.chapter_index
        picture = self.document_pictures[slot] if 0 <= slot < len(self.document_pictures) else self.document_picture
        paintable = picture.get_paintable()
        return getattr(paintable, "source_box", DEFAULT_BOX)

    def scan_source_offset(self, offset):
        return source_fraction(offset, self.scan_source_box())

    def scan_view_offset(self, offset):
        return view_fraction(offset, self.scan_source_box())

    def set_scan_destination(self, page, half, pending):
        if not self.is_paged():
            self._scan_half = 0
            return
        # A destination is expressed in original page coordinates. If a
        # stored quote or link lies outside a manual/known automatic crop,
        # reveal the original temporarily instead of silently hiding it.
        target = None
        if isinstance(pending, dict) and fixed_quote_bounds(pending) is not None:
            target = tuple(fixed_quote_bounds(pending))
        elif isinstance(pending, tuple) and len(pending) == 2 and pending[1] is not None:
            x,y = pending[1]
            intrinsic = self.page_document.page_rotation(page) if hasattr(self.page_document,"page_rotation") else 0
            x,y = rotate_point(x if x is not None else .5,y if y is not None else .5,intrinsic)
            target = x,y,x,y
        if not self._scan_settings["split"]:
            self._scan_half = 0
        elif half in (0, 1):
            self._scan_half = half
        elif target:
            self._scan_half = half_for_point(self._scan_settings,(target[0]+target[2])/2)
        else:
            self._scan_half = 0
        if target and not self._scan_original:
            with self._scan_analysis.lock:
                automatic = self._scan_analysis.items.get(page)
            box = scan_box(self._scan_settings,page,self._scan_half,automatic or DEFAULT_BOX,
                           split=self.reading_spread_size()==1)
            unknown = self._scan_settings["mode"]=="auto" and automatic is None
            if (unknown or target[0]<box[0] or target[1]<box[1]
                    or target[2]>box[2] or target[3]>box[3]):
                self._scan_original=True
                with self.scan_original_button.handler_block(self._scan_original_handler):
                    self.scan_original_button.set_active(True)

    def turn_scan_half(self, direction, *, backwards_bottom=False, animate=True):
        if not self.scan_split_active():
            return False
        target = next_half(self.chapter_index, self._scan_half, direction, len(self.book.chapters))
        if target is not None:
            if animate:
                self.start_page_transition(direction)
            self.display_chapter(target[0], 100000 if direction < 0 and backwards_bottom else 0,
                                 auto_scroll=True, scan_half=target[1])
        return True

    def save_scan_settings(self, settings):
        try:
            self.library.save_feature(self.record["id"], "document_scan", settings)
        except (ValueError, KeyError, OSError) as exc:
            self.show_error(_("Could not save the library"), exc)
            return False
        self._scan_settings = normalize_scan(settings)
        return True

    def save_scan_zoom(self, value):
        settings = dict(self._scan_settings, zoom=value)
        if settings["zoom"] != self._scan_settings["zoom"]:
            if not self.save_scan_settings(settings):
                with self.document_zoom.handler_block(self.document_zoom_handler):
                    self.document_zoom.set_value(self._scan_settings["zoom"])
                return False
        return True

    def toggle_scan_original(self, control):
        if not self.is_paged() or not self.book:
            return
        offset = self.current_offset()
        self._scan_original = control.get_active()
        self.reader_tools_button.popdown()
        self.render_document_page(offset, image_only=self._document_ready)

    def show_scan_settings(self, _button=None):
        if not self.is_paged() or not self._document_ready or self._restoring:
            return
        from .app import DocumentPaintable, button, label, translated_dropdown
        from .scan_view import ScanLayout
        from .tasks import OperationToken
        from .native_process import native_process_cancellation
        from .shelf_ui import dialog
        self.reader_tools_button.popdown()
        self.pause_auto_scroll(keep_viewport=True)
        record, page = self.record, self.chapter_index
        texture = self.document_picture.get_paintable().texture
        rotation = record.get("document_rotation",0)
        settings = normalize_scan(self._scan_settings)
        win, outer = dialog(self, _("Scanned books"), "editor")
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.START)
        scroll = Gtk.ScrolledWindow(child=panel, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    min_content_height=240,max_content_height=520,propagate_natural_height=True)
        outer.append(scroll)

        def row(title, control):
            line = Gtk.Box(spacing=8)
            caption = label(title, wrap=True);caption.set_hexpand(True)
            line.append(caption);line.append(control);panel.append(line)
            return line

        preview = Gtk.Picture.new_for_paintable(texture)
        preview.set_content_fit(Gtk.ContentFit.CONTAIN)
        preview.set_can_shrink(True)
        overlay = Gtk.Overlay(child=preview, height_request=190,
                              halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        drawing = Gtk.DrawingArea()
        overlay.add_overlay(drawing);panel.append(overlay)
        mode=translated_dropdown([_("Original"),_("Automatic"),_("Manual")])
        mode.set_selected(("original","auto","manual").index(settings["mode"]))
        row(_("Page margins"), mode)
        scope=translated_dropdown([_("Current page"),_("All pages"),_("Odd pages"),_("Even pages")])
        scope.set_selected(0)
        scope_row=row(_("Apply to"),scope)
        box=manual_box(settings,page)
        values=(box[0]*100,box[1]*100,(1-box[2])*100,(1-box[3])*100)
        margins=[]
        margin_rows=[]
        for title, value in zip((_("Left"),_("Top"),_("Right"),_("Bottom")),values):
            control=Gtk.SpinButton.new_with_range(0,75,1)
            control.set_value(value);control.set_width_chars(4)
            margin_rows.append(row(title+" (%)",control));margins.append(control)
        split=Gtk.Switch(active=settings["split"],valign=Gtk.Align.CENTER)
        row(_("Split scanned spread"),split)
        fold=Gtk.SpinButton.new_with_range(15,85,1);fold.set_value(settings["fold"]*100)
        fold_row=row(_("Fold position, %"),fold)
        order=Gtk.Switch(active=settings["rtl"],valign=Gtk.Align.CENTER)
        order_row=row(_("Right to left"),order)
        contrast=Gtk.SpinButton.new_with_range(80,140,5);contrast.set_value(settings["contrast"])
        row(_("Text contrast, %"),contrast)
        brightness=Gtk.SpinButton.new_with_range(-20,20,2);brightness.set_value(settings["brightness"])
        row(_("Brightness adjustment, %"),brightness)
        status=label("",wrap=True);outer.append(status)
        footer=Gtk.Box(spacing=8,halign=Gtk.Align.END);outer.append(footer)

        def raw_box():
            a,b,c,d=(c.get_value()/100 for c in margins)
            return a,b,1-c,1-d

        def current_box():
            choice=mode.get_selected()
            if choice==0:return DEFAULT_BOX
            if choice==1:
                with self._scan_analysis.lock:
                    return self._scan_analysis.items.get(page,DEFAULT_BOX)
            return checked_box(raw_box())

        def draft_settings():
            return dict(settings,mode=("original","auto","manual")[mode.get_selected()],
                        split=split.get_active(),fold=fold.get_value()/100,rtl=order.get_active(),
                        contrast=contrast.get_value(),brightness=brightness.get_value())

        analysis_token=OperationToken()
        analysis_requested=False
        analysis=self._scan_analysis
        document=self.page_document

        def analyze():
            with native_process_cancellation(analysis_token):
                return analysis.box(document,page)

        def refresh(*_args):
            nonlocal analysis_requested
            if mode.get_selected()==1 and not analysis_requested:
                with analysis.lock:
                    missing=page not in analysis.items
                if missing:
                    analysis_requested=True
                    def done(_future):
                        if not analysis_token.cancelled and win.get_visible():
                            drawing.queue_draw()
                        return GLib.SOURCE_REMOVE
                    self.executor.submit(analyze).add_done_callback(lambda future:GLib.idle_add(done,future))
            # Preview correction without modifying the source texture.
            tw,th = texture.get_width(),texture.get_height()
            preview_scale = min(360/tw,190/th,1)
            preview_width,preview_height = max(1,round(tw*preview_scale)),max(1,round(th*preview_scale))
            layout=ScanLayout(preview_width,preview_height,tw,1,
                              DEFAULT_BOX,contrast.get_value(),brightness.get_value())
            preview.set_paintable(DocumentPaintable(texture,layout.logical_width,layout.logical_height,layout))
            manual=mode.get_selected()==2
            scope_row.set_visible(manual)
            for item in margin_rows:item.set_visible(manual)
            fold_row.set_visible(split.get_active());order_row.set_visible(split.get_active())
            drawing.queue_draw()
        for control in (mode,scope):control.connect("notify::selected",refresh)
        for control in (*margins,fold,contrast,brightness):control.connect("value-changed",refresh)
        split.connect("notify::active",refresh);order.connect("notify::active",refresh)

        def draw(area,cr,width,height):
            x,y,w,h=picture_bounds(width,height,texture.get_width(),texture.get_height())
            if not w or not h:return
            a,b,c,d=rotated_box(current_box(),rotation)
            cr.set_source_rgba(0,0,0,.4)
            for rect in ((x,y,w,b*h),(x,y+d*h,w,(1-d)*h),(x,y+b*h,a*w,(d-b)*h),(x+c*w,y+b*h,(1-c)*w,(d-b)*h)):
                cr.rectangle(*rect)
            cr.fill()
            cr.set_source_rgb(.95,.74,.24);cr.set_line_width(2)
            cr.rectangle(x+a*w,y+b*h,(c-a)*w,(d-b)*h);cr.stroke()
            if mode.get_selected()==2:
                for u,v in ((a,b),(a,d),(c,b),(c,d)):
                    cr.rectangle(x+u*w-3,y+v*h-3,6,6)
                cr.fill()
            if split.get_active():
                pos=fold.get_value()/100
                u,v=rotate_point(pos,0,rotation);s,t=rotate_point(pos,1,rotation)
                cr.set_source_rgb(.30,.75,.9);cr.move_to(x+u*w,y+v*h);cr.line_to(x+s*w,y+t*h);cr.stroke()
        drawing.set_draw_func(draw)
        drag=Gtk.GestureDrag(button=1);drawing.add_controller(drag)
        origin=None
        def start(_gesture, x, y):
            nonlocal origin
            origin = None
            left, top, w, h = picture_bounds(drawing.get_width(), drawing.get_height(),
                                             texture.get_width(), texture.get_height())
            if min(w,h) <= 0:
                return
            u,v = rotate_point((x-left)/w, (y-top)/h, (-rotation)%360)
            if split.get_active() and abs(u-fold.get_value()/100) <= .035:
                origin = x,y,w,h,"fold",False,False
            elif mode.get_selected() == 2:
                a,b,c,d = raw_box()
                origin = x,y,w,h,"corner",abs(u-a)<abs(u-c),abs(v-b)<abs(v-d)

        def update(_gesture, dx, dy):
            if origin is None:
                return
            x,y,w,h,kind,left_edge,top_edge = origin
            l,t,_,_ = picture_bounds(drawing.get_width(),drawing.get_height(),
                                     texture.get_width(),texture.get_height())
            u,v = rotate_point((x+dx-l)/w,(y+dy-t)/h,(-rotation)%360)
            if kind == "fold":
                fold.set_value(max(15,min(85,u*100)))
                return
            a,b,c,d = raw_box()
            if left_edge:
                margins[0].set_value(max(0,min(c-.12,u))*100)
            else:
                margins[2].set_value((1-min(1,max(a+.12,u)))*100)
            if top_edge:
                margins[1].set_value(max(0,min(d-.12,v))*100)
            else:
                margins[3].set_value((1-min(1,max(b+.12,v)))*100)

        def end(*_args):
            nonlocal origin
            origin = None
        drag.connect("drag-begin",start)
        drag.connect("drag-update",update)
        drag.connect("drag-end",end)
        drag.connect("cancel",end)

        def reset(_button):
            mode.set_selected(0)
            for control in margins:control.set_value(0)
            split.set_active(False);fold.set_value(50);order.set_active(False)
            contrast.set_value(100);brightness.set_value(0)
            settings.update(all=DEFAULT_BOX,odd=None,even=None,pages={})
            refresh()
        def apply(_button):
            if self.record is not record or self.chapter_index!=page:return
            draft=draft_settings()
            if draft["mode"]=="manual":
                raw=raw_box()
                if not valid_crop_size(raw):
                    status.set_label(_("Invalid margins"));return
                try:draft=scoped_crop(draft,("page","all","odd","even")[scope.get_selected()],page,raw)
                except ValueError:status.set_label(_("Too many individual page settings"));return
            offset=self.current_offset()
            old=self._scan_settings
            if not self.save_scan_settings(draft):return
            if not old["split"] or not draft["split"]:self._scan_half=0
            elif old["rtl"]!=draft["rtl"]:self._scan_half=1-self._scan_half
            self._scan_original=False
            with self.scan_original_button.handler_block(self._scan_original_handler):
                self.scan_original_button.set_active(False)
            win.destroy()
            self.render_document_page(offset,image_only=self._document_ready)
            self.queue_progress_save()
        footer.append(button(_("Reset"),reset))
        footer.append(button(_("Cancel"),lambda *_:win.destroy()))
        accept=button(_("Apply"),apply);accept.add_css_class("suggested-action");footer.append(accept)
        win.connect("notify::visible",lambda window,_prop:analysis_token.cancel() if not window.get_visible() else None)
        refresh();win.present()
