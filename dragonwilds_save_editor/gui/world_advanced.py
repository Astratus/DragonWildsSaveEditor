"""Advanced world views (sub-tabs of the World tab).

AdvancedBrowser: a lazy tree of every object of the focused world (ctx.world), grouped by level
(global objects first, then each level's placed NOBJ and spawned SPWN records), with every
decoded property and its type. Read-only unless the app-wide experimental toggle
(ctx.experimental_enabled, Options > Enable experimental world edits) is on; then the types
dragonwilds_save_editor.world_browser can encode are editable. Quest-sensitive objects
(switches, levers, seals, doors, altars, world events, WorldProgressManager) get a specific
desync warning and a second confirmation. Edits stay in memory (ctx.mark_world_dirty); only the
app's world Save writes the file.

EmbeddedJsonView: the JSON documents crafting stations, weather and world events keep in world
properties (dragonwilds_save_editor.world_json), shown decoded and read-only; with the
experimental toggle on, editable as text with validation (must parse, same keys / list lengths /
value types, re-written in the game's format). World-event edits warn and ask twice.
"""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .. import world_browser as WB
from .. import world_json as WJ

TITLE = "Advanced world browser"
READ_ONLY_NOTE = ("Read-only. To edit raw values, turn on Options > Enable experimental world edits.")
EDIT_NOTE = ("EXPERIMENTAL EDITING ON: scalar, string, name, GUID, vector and array values can be "
             "edited (double-click or \"Edit value...\"). Everything else is read-only.")
CONFIRM_TAIL = ("\n\nThis is EXPERIMENTAL: the file stays structurally valid, but the in-game effect is "
                "unknown. Nothing is written until you save the world; saving first snapshots every "
                "character and world save and backs up this .sav.")
MAX_RESULTS = 2000


def _experimental(ctx):
    var = getattr(ctx, "experimental_enabled", None)
    try:
        return bool(var.get()) if var is not None else False
    except Exception:
        return False


def ask_multiline(parent, title, prompt, initial):
    """Modal dialog with a multi-line text box. Returns the text (newlines kept) or None."""
    top = tk.Toplevel(parent)
    top.title(title)
    top.transient(parent.winfo_toplevel())
    ttk.Label(top, text=prompt, wraplength=600, justify="left", padding=8).pack(fill="x")
    box = tk.Text(top, width=80, height=16, wrap="none", undo=True)
    box.pack(fill="both", expand=True, padx=8)
    box.insert("1.0", initial)
    result = {}

    def ok():
        result["text"] = box.get("1.0", "end-1c")
        top.destroy()
    bar = ttk.Frame(top, padding=8)
    bar.pack(fill="x")
    ttk.Button(bar, text="Cancel", command=top.destroy).pack(side="right")
    ttk.Button(bar, text="OK", command=ok).pack(side="right", padx=4)
    top.grab_set()
    box.focus_set()
    parent.wait_window(top)
    return result.get("text")


def _view_kept(ctx):
    """True after an edit, an "allow saving anyway" or a new file written elsewhere."""
    kept = getattr(ctx, "world_view_kept", None)
    return kept() if kept is not None else getattr(ctx, "world_event", None) == "edit"


def _trace_experimental(ctx, fn):
    var = getattr(ctx, "experimental_enabled", None)
    if var is not None and hasattr(var, "trace_add"):
        var.trace_add("write", lambda *a: fn())


class AdvancedBrowser(ttk.Frame):
    def __init__(self, master, ctx):
        super().__init__(master, padding=6)
        self.ctx = ctx
        self._nodes = {}          # iid -> ("level"|"group"|"obj"|"prop", payload...)
        self._pending = {}        # placeholder parent iid -> callable filling it
        self._n = 0
        self._shown_world = None
        self.mode_var = tk.StringVar()
        self.detail_var = tk.StringVar()
        self.count_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.field_var = tk.StringVar(value="any")
        self._build()
        ctx.on_world_change(self._on_world_change)
        _trace_experimental(ctx, self._update_buttons)
        self.rebuild()

    @property
    def world(self):
        return self.ctx.world

    # ---- layout --------------------------------------------------------------------
    def _build(self):
        self.mode_label = ttk.Label(self, textvariable=self.mode_var, wraplength=1000, justify="left",
                                    padding=(6, 3))
        self.mode_label.pack(fill="x")
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(4, 4))
        ttk.Label(bar, text="Filter:").pack(side="left")
        e = ttk.Entry(bar, textvariable=self.search_var, width=36)
        e.pack(side="left", padx=4)
        e.bind("<Return>", lambda ev: self.apply_filter())
        ttk.Label(bar, text="in").pack(side="left")
        ttk.Combobox(bar, textvariable=self.field_var, values=WB.SEARCH_FIELDS, state="readonly",
                     width=9).pack(side="left", padx=4)
        ttk.Button(bar, text="Filter", command=self.apply_filter).pack(side="left")
        ttk.Button(bar, text="Clear", command=self.clear_filter).pack(side="left", padx=4)
        ttk.Label(bar, textvariable=self.count_var).pack(side="left", padx=8)

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        cols = ("type", "size", "value")
        self.tree = ttk.Treeview(frame, columns=cols, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Level / object / property")
        self.tree.column("#0", width=430)
        for c, h, w in zip(cols, ("Type", "Size", "Value"), (120, 70, 480)):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w", stretch=(c == "value"))
        ys = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.tree.tag_configure("ro", foreground="#7a7a7a")
        self.tree.tag_configure("sens", foreground="#a3410b")
        self.tree.bind("<<TreeviewOpen>>", self._on_open)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._on_select())
        self.tree.bind("<Double-1>", lambda e: self.edit_selected() if self._selected_prop() else None)

        bottom = ttk.Frame(self)
        bottom.pack(fill="x", pady=(4, 0))
        ttk.Label(bottom, textvariable=self.detail_var, wraplength=760, justify="left").pack(
            side="left", fill="x", expand=True)
        self.btn_edit = ttk.Button(bottom, text="Edit value (experimental)...", command=self.edit_selected)
        self.btn_edit.pack(side="right")
        self.btn_copy = ttk.Button(bottom, text="Copy path", command=self.copy_path)
        self.btn_copy.pack(side="right", padx=4)

    # ---- tree building ---------------------------------------------------------------------
    def _iid(self):
        self._n += 1
        return "n%d" % self._n

    def _insert(self, parent, text, values=(), node=None, tags=(), lazy=None):
        iid = self._iid()
        self.tree.insert(parent, "end", iid=iid, text=text, values=values, tags=tags)
        if node is not None:
            self._nodes[iid] = node
        if lazy is not None:
            self.tree.insert(iid, "end", iid=iid + "~", text="...")
            self._pending[iid] = lazy
        return iid

    def _on_open(self, _event=None):
        iid = self.tree.focus()
        self.expand(iid)

    def expand(self, iid):
        """Fill a lazily built node (no-op if already filled)."""
        fill = self._pending.pop(iid, None)
        if fill is None:
            return
        if self.tree.exists(iid + "~"):
            self.tree.delete(iid + "~")
        fill(iid)

    def _clear(self):
        self.tree.delete(*self.tree.get_children())
        self._nodes.clear()
        self._pending.clear()

    def rebuild(self):
        """Full redraw from ctx.world (keeps the current filter)."""
        self._shown_world = self.world
        if self.search_var.get().strip():
            self.apply_filter()
        else:
            self._fill_levels()
        self._update_buttons()

    def _level_label(self, lv):
        return "Global objects (%s)" % lv.level_name if lv.is_global else lv.name

    def _fill_levels(self):
        self._clear()
        w = self.world
        if w is None:
            self.count_var.set("No world loaded.")
            return
        rows = WB.level_summary(w)
        for lv, placed, spawned in rows:
            n = len(placed) + len(spawned)
            self._insert("", self._level_label(lv), ("level", "", "%d object(s)" % n), ("level", lv),
                         lazy=(lambda iid, p=placed, s=spawned, g=lv.is_global: self._fill_groups(iid, p, s, g)))
        self.count_var.set("%d objects in %d levels" % (w.object_count(), len(rows)))

    def _fill_groups(self, iid, placed, spawned, is_global):
        for label, objs in (("Global objects (NOBJ)" if is_global else "Placed (NOBJ)", placed),
                            ("Spawned (SPWN)", spawned)):
            if objs:
                self._insert(iid, "%s: %d" % (label, len(objs)), ("group", "", ""), ("group", objs),
                             lazy=(lambda i, o=objs: self._fill_objects(i, o)))

    def _fill_objects(self, iid, objs):
        for o in objs:
            self._insert_object(iid, o)

    def _insert_object(self, parent, obj, open_props=False):
        sens = WB.sensitivity(obj)
        text = "%s  %s" % (obj.short_class, obj.label)
        kind = WB.object_kind(obj)
        values = ("%s (%s)" % (obj.kind, kind), "",
                  ("QUEST-SENSITIVE: %s | %s" % (sens["category"], obj.class_name)) if sens else obj.class_name)
        iid = self._insert(parent, text, values, ("obj", obj), tags=("sens",) if sens else (),
                           lazy=(lambda i, o=obj: self._fill_props(i, o, o.block.props)))
        if open_props:
            self.expand(iid)
            self.tree.item(iid, open=True)
        return iid

    def _prop_values(self, prop):
        return (prop.type_name, len(prop.raw), WB.display_value(prop))

    def _fill_props(self, iid, obj, props):
        for p in props:
            tags = () if WB.is_editable(p) else ("ro",)
            pid = self._insert(iid, p.path, self._prop_values(p), ("prop", obj, p), tags=tags)
            if p.component is not None:
                self._fill_props(pid, obj, p.component.props)

    # ---- filter -------------------------------------------------------------------------------
    def apply_filter(self, text=None, field=None):
        """Show only objects matching the filter (class / name / property path)."""
        if text is not None:
            self.search_var.set(text)
        if field is not None:
            self.field_var.set(field)
        q = self.search_var.get().strip()
        if not q:
            self._fill_levels()
            return []
        self._clear()
        w = self.world
        if w is None:
            self.count_var.set("No world loaded.")
            return []
        hits = WB.search(w, q, self.field_var.get() or "any")
        by_level = {}
        for o, paths in hits[:MAX_RESULTS]:
            by_level.setdefault(o.level.name, (o.level, []))[1].append((o, paths))
        for _name, (lv, items) in by_level.items():
            lid = self._insert("", self._level_label(lv), ("level", "", "%d match(es)" % len(items)),
                               ("level", lv))
            self.tree.item(lid, open=True)
            for o, paths in items:
                self._insert_object(lid, o, open_props=bool(paths))
        more = " (first %d shown)" % MAX_RESULTS if len(hits) > MAX_RESULTS else ""
        self.count_var.set("%d matching object(s)%s" % (len(hits), more))
        self._update_buttons()
        return [o for o, _ in hits]

    def clear_filter(self):
        self.search_var.set("")
        self._fill_levels()
        self._update_buttons()

    # ---- selection ------------------------------------------------------------------------------
    def _selected_node(self):
        sel = self.tree.selection()
        return self._nodes.get(sel[0]) if sel else None

    def _selected_prop(self):
        n = self._selected_node()
        return (n[1], n[2]) if n and n[0] == "prop" else None

    def _selected_object(self):
        n = self._selected_node()
        if not n:
            return None
        if n[0] == "obj":
            return n[1]
        if n[0] == "prop":
            return n[1]
        return None

    def select(self, obj, prop_path=None):
        """Select (and reveal) an object or one of its properties. Returns the iid or None."""
        self.apply_filter(obj.label, "name")
        for iid, n in list(self._nodes.items()):
            if n[0] == "obj" and n[1] is obj:
                self.expand(iid)
                self.tree.item(iid, open=True)
                target = iid
                if prop_path is not None:
                    target = next((i for i, m in self._nodes.items()
                                   if m[0] == "prop" and m[1] is obj and m[2].path == prop_path), None)
                    if target is None:
                        return None
                    self.tree.see(target)
                self.tree.selection_set(target)
                self.tree.focus(target)
                self._on_select()
                return target
        return None

    def _on_select(self):
        n = self._selected_node()
        if not n:
            self.detail_var.set("")
        elif n[0] == "prop":
            obj, p = n[1], n[2]
            reason = WB.read_only_reason(p)
            sens = WB.sensitivity(obj, p.path)
            parts = [WB.property_path(obj, p), "%s, %d bytes" % (p.type_name, len(p.raw)),
                     ("read-only: %s" % reason) if reason else "editable with experimental edits on"]
            if sens:
                parts.append("SENSITIVE (%s)" % sens["category"])
            self.detail_var.set(" | ".join(parts))
        elif n[0] == "obj":
            obj = n[1]
            sens = WB.sensitivity(obj)
            self.detail_var.set("%s | %s | %s%s" % (WB.property_path(obj), obj.class_name, WB.object_kind(obj),
                                                    " | QUEST-SENSITIVE (%s)" % sens["category"] if sens else ""))
        else:
            self.detail_var.set("")
        self._update_buttons()

    def _update_buttons(self):
        exp = _experimental(self.ctx)
        self.mode_var.set(EDIT_NOTE if exp else READ_ONLY_NOTE)
        self.mode_label.configure(background="#fde7e9" if exp else "#eef3fb",
                                  foreground="#8a1c1c" if exp else "#1a4d8f")
        sp = self._selected_prop()
        self.btn_edit.state(["!disabled"] if exp and sp and WB.is_editable(sp[1]) else ["disabled"])
        self.btn_copy.state(["!disabled"] if self._selected_object() is not None else ["disabled"])

    # ---- actions ---------------------------------------------------------------------------------
    def copy_path(self):
        """Put the selected object's or property's path on the clipboard. Returns it."""
        n = self._selected_node()
        if not n or n[0] not in ("obj", "prop"):
            return None
        path = WB.property_path(n[1], n[2] if n[0] == "prop" else None)
        self.clipboard_clear()
        self.clipboard_append(path)
        self.ctx.status("Copied %s" % path)
        return path

    def edit_selected(self, text=None):
        """Edit the selected property (experimental toggle required). Returns True if changed,
        False if unchanged, None if refused or cancelled."""
        if not _experimental(self.ctx):
            messagebox.showinfo(TITLE, READ_ONLY_NOTE, parent=self)
            return None
        sp = self._selected_prop()
        if sp is None:
            messagebox.showinfo(TITLE, "Select a property first.", parent=self)
            return None
        obj, p = sp
        reason = WB.read_only_reason(p)
        if reason:
            messagebox.showinfo(TITLE, "%s is read-only: %s." % (p.path, reason), parent=self)
            return None
        try:
            WB.check_unique(obj, p)
        except ValueError as e:
            messagebox.showinfo(TITLE, str(e), parent=self)
            return None
        sens = WB.sensitivity(obj, p.path)
        if text is None:
            prompt = "%s\n%s\n\n%s" % (WB.property_path(obj, p), WB.type_hint(p),
                                       "SENSITIVE (%s): you will be warned before the edit." % sens["category"]
                                       if sens else "")
            initial = WB.edit_text(p)
            if "\n" in initial or "\r" in initial:
                text = ask_multiline(self, TITLE, prompt, initial)
            else:
                text = simpledialog.askstring(TITLE, prompt, initialvalue=initial, parent=self)
            if text is None:
                return None
        try:
            new = WB.parse_value(p, text)
        except (ValueError, ArithmeticError) as e:
            messagebox.showerror(TITLE, "Not a valid %s value:\n\n%s" % (p.type_name, e), parent=self)
            return None
        if new == p.raw:
            self.ctx.status("%s unchanged" % p.path)
            return False
        old = WB.display_value(p)
        change = "Set %s on %s %s\nfrom %s\nto %s?" % (p.path, obj.short_class, obj.label, old, text)
        if sens:
            if not messagebox.askyesno(TITLE, sens["warning"] + "\n\n" + change, icon="warning",
                                       default=messagebox.NO, parent=self):
                return None
            if not messagebox.askyesno(TITLE, WB.second_confirmation_text(obj, p.path, sens["category"]),
                                       icon="warning", default=messagebox.NO, parent=self):
                return None
        elif not messagebox.askyesno(TITLE, change + CONFIRM_TAIL, icon="warning",
                                     default=messagebox.NO, parent=self):
            return None
        try:
            changed = self.world.set_raw_property(obj, p.path, new)
        except Exception as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        self.ctx.mark_world_dirty("Advanced: %s %s: %s -> %s" % (obj.label, p.path, old, WB.display_value(p)))
        return changed

    # ---- world changes ------------------------------------------------------------------------------
    def _on_world_change(self):
        if self.world is not None and self.world is self._shown_world and _view_kept(self.ctx):
            self.refresh_values()
        else:
            self.rebuild()

    def refresh_values(self):
        """Redraw the values of the property rows shown (after an in-memory edit)."""
        for iid, n in self._nodes.items():
            if n[0] == "prop" and self.tree.exists(iid):
                self.tree.item(iid, values=self._prop_values(n[2]))
        self._on_select()

    def refresh(self):
        self.rebuild()


# ---------------------------------------------------------------------------
# Station, weather and world-event data (embedded JSON)
# ---------------------------------------------------------------------------
JSON_TITLE = "Stations, weather and world events"
JSON_READ_ONLY = ("Read-only view of the JSON the game stores for crafting stations, weather and world "
                  "events. To edit it, turn on Options > Enable experimental world edits.")
JSON_EDIT_NOTE = ("EXPERIMENTAL EDITING ON: weather and world-event JSON can be edited below (\"Apply edit\"). "
                  "It must parse and keep the same keys, list lengths and value types (numbers may change "
                  "between whole and fractional); it is re-written in the game's own format. World-event "
                  "edits warn and ask twice. Station data stays view-only.")


class EmbeddedJsonView(ttk.Frame):
    def __init__(self, master, ctx):
        super().__init__(master, padding=6)
        self.ctx = ctx
        self.entries = []
        self._current = None          # index into self.entries
        self._shown_world = None
        self.mode_var = tk.StringVar()
        self.check_var = tk.StringVar()
        self._build()
        ctx.on_world_change(self._on_world_change)
        _trace_experimental(ctx, self._update_state)
        self.rebuild()

    @property
    def world(self):
        return self.ctx.world

    def _build(self):
        self.mode_label = ttk.Label(self, textvariable=self.mode_var, wraplength=1000, justify="left",
                                    padding=(6, 3))
        self.mode_label.pack(fill="x")
        pane = ttk.PanedWindow(self, orient="horizontal")
        pane.pack(fill="both", expand=True, pady=(4, 0))

        left = ttk.Frame(pane)
        self.list = ttk.Treeview(left, columns=("kind", "object", "prop", "size"), show="headings",
                                 selectmode="browse")
        for c, h, w in (("kind", "Kind", 80), ("object", "Object", 200), ("prop", "Property", 200),
                        ("size", "Chars", 60)):
            self.list.heading(c, text=h)
            self.list.column(c, width=w, anchor="w", stretch=(c == "prop"))
        ys = ttk.Scrollbar(left, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=ys.set)
        self.list.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        self.list.bind("<<TreeviewSelect>>", lambda e: self._on_pick())
        pane.add(left, weight=1)

        right = ttk.Frame(pane)
        self.data_tree = ttk.Treeview(right, columns=("value",), show="tree headings", height=10)
        self.data_tree.heading("#0", text="Decoded (read-only)")
        self.data_tree.heading("value", text="Value")
        self.data_tree.column("#0", width=300)
        self.data_tree.column("value", width=300, stretch=True)
        self.data_tree.pack(fill="both", expand=True)
        ttk.Label(right, text="JSON (as stored by the game):").pack(anchor="w", pady=(6, 0))
        tf = ttk.Frame(right)
        tf.pack(fill="both", expand=True)
        self.text = tk.Text(tf, height=12, wrap="none", undo=True, tabs=("2c",))
        tys = ttk.Scrollbar(tf, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=tys.set)
        self.text.grid(row=0, column=0, sticky="nsew")
        tys.grid(row=0, column=1, sticky="ns")
        tf.rowconfigure(0, weight=1)
        tf.columnconfigure(0, weight=1)
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(4, 0))
        self.btn_check = ttk.Button(bar, text="Validate", command=self.validate_text)
        self.btn_apply = ttk.Button(bar, text="Apply edit (experimental)...", command=self.apply_edit)
        self.btn_revert = ttk.Button(bar, text="Revert text", command=self.revert_text)
        self.btn_copy = ttk.Button(bar, text="Copy path", command=self.copy_path)
        for b in (self.btn_check, self.btn_apply, self.btn_revert, self.btn_copy):
            b.pack(side="left", padx=(0, 4))
        ttk.Label(bar, textvariable=self.check_var, wraplength=500, justify="left").pack(side="left", padx=6)
        pane.add(right, weight=2)

    # ---- data -------------------------------------------------------------------------
    def rebuild(self, keep=None):
        self._shown_world = self.world
        self.list.delete(*self.list.get_children())
        self.entries = []
        self._current = None
        if self.world is not None:
            try:
                self.entries = WJ.find_entries(self.world)
            except Exception as e:   # fail soft
                self.check_var.set("Could not scan the world: %s" % e)
        for i, e in enumerate(self.entries):
            self.list.insert("", "end", iid="e%d" % i,
                             values=(e.kind, "%s  %s" % (e.obj.short_class, e.obj.label), e.prop.path, len(e.text)))
        idx = next((i for i, e in enumerate(self.entries) if e.path == keep), None) if keep else None
        if idx is not None:
            self.select(idx)
        else:
            self._show(None)
        self._update_state()

    def _pending_edit(self):
        """(entry path, stored text, editor text) if the editor holds unapplied changes."""
        e = self.current()
        if e is None or not e.editable:
            return None
        t = self.editor_text()
        return None if t == e.text.replace("\r\n", "\n") else (e.path, e.text, t)

    def _on_world_change(self):
        cur = self.current()
        keep = cur.path if cur is not None else None
        old_file = self._shown_world.path if self._shown_world is not None else None
        same_file = self.world is not None and old_file is not None and self.world.path == old_file
        pending = self._pending_edit()
        self.rebuild(keep if same_file else None)
        if pending:
            e = self.current()
            if e is not None and e.path == pending[0] and e.text == pending[1]:
                # an unrelated change (another edit, a save, a reload): keep the unapplied text
                self.set_editor_text(pending[2])
                self.check_var.set("Your unapplied edit was kept (not applied yet).")
            else:
                self.check_var.set("Your unapplied JSON edit was discarded: the entry changed or "
                                   "another world was opened.")

    def select(self, index):
        iid = "e%d" % index
        self.list.selection_set(iid)
        self.list.see(iid)
        self._on_pick()

    def _on_pick(self):
        sel = self.list.selection()
        self._show(int(sel[0][1:]) if sel else None)

    def _show(self, index):
        self._current = index
        self.data_tree.delete(*self.data_tree.get_children())
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.check_var.set("")
        if index is not None:
            e = self.entries[index]
            try:
                data = e.load()
                for name, details in WJ.summary(e, data):
                    self.data_tree.insert("", "end", text="Summary: %s" % name, values=(details,))
                self._add_json("", "$", data)
            except Exception as ex:
                self.check_var.set("Could not decode: %s" % ex)
            self.text.insert("1.0", e.text.replace("\r\n", "\n"))
            self.text.edit_reset()
            if not e.editable:
                self.check_var.set(e.read_only_reason)
        self._update_state()

    def _add_json(self, parent, key, value):
        iid = self.data_tree.insert(parent, "end", text=WJ.node_label(key, value), values=(WJ.leaf_text(value),))
        if isinstance(value, dict):
            for k, v in value.items():
                self._add_json(iid, k, v)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                self._add_json(iid, i, v)

    def _update_state(self):
        exp = _experimental(self.ctx)
        self.mode_var.set(JSON_EDIT_NOTE if exp else JSON_READ_ONLY)
        self.mode_label.configure(background="#fde7e9" if exp else "#eef3fb",
                                  foreground="#8a1c1c" if exp else "#1a4d8f")
        has = self._current is not None
        can = exp and has and self.current().editable
        self.text.configure(state="normal" if can else "disabled")
        for b in (self.btn_apply, self.btn_revert):
            b.state(["!disabled"] if can else ["disabled"])
        for b in (self.btn_check, self.btn_copy):
            b.state(["!disabled"] if has else ["disabled"])

    # ---- actions --------------------------------------------------------------------------
    def current(self):
        return self.entries[self._current] if self._current is not None else None

    def editor_text(self):
        return self.text.get("1.0", "end-1c")

    def set_editor_text(self, text):
        state = str(self.text.cget("state"))
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state=state)

    def revert_text(self):
        e = self.current()
        if e is not None:
            self.set_editor_text(e.text.replace("\r\n", "\n"))
            self.check_var.set("")

    def copy_path(self):
        e = self.current()
        if e is None:
            return None
        self.clipboard_clear()
        self.clipboard_append(e.path)
        self.ctx.status("Copied %s" % e.path)
        return e.path

    def validate_text(self, text=None):
        """Check the editor text. Returns the text that would be stored, or None (message shown)."""
        e = self.current()
        if e is None:
            return None
        try:
            out = WJ.validate(e, self.editor_text() if text is None else text)
        except (ValueError, ArithmeticError) as ex:
            self.check_var.set("Invalid: %s" % ex)
            return None
        self.check_var.set("Valid. %s" % ("No changes." if out == e.text else "Changed; not applied yet."))
        return out

    def apply_edit(self, text=None):
        """Validate and store the edit in memory. True if changed, False if unchanged, None if
        refused, invalid or cancelled."""
        if not _experimental(self.ctx):
            messagebox.showinfo(JSON_TITLE, JSON_READ_ONLY, parent=self)
            return None
        e = self.current()
        if e is None:
            messagebox.showinfo(JSON_TITLE, "Select a station, weather or world-event entry first.", parent=self)
            return None
        if not e.editable:
            messagebox.showinfo(JSON_TITLE, e.read_only_reason, parent=self)
            return None
        text = self.editor_text() if text is None else text
        out = self.validate_text(text)
        if out is None:
            messagebox.showerror(JSON_TITLE, self.check_var.get(), parent=self)
            return None
        if out == e.text:
            self.ctx.status("%s unchanged" % e.prop.path)
            return False
        change = "Store the edited %s JSON of %s %s (%s)?" % (e.kind, e.obj.short_class, e.obj.label, e.prop.path)
        sens = WB.sensitivity(e.obj, e.prop.path)
        if sens:
            if not messagebox.askyesno(JSON_TITLE, sens["warning"] + "\n\n" + change, icon="warning",
                                       default=messagebox.NO, parent=self):
                return None
            if not messagebox.askyesno(JSON_TITLE, WB.second_confirmation_text(e.obj, e.prop.path, sens["category"]),
                                       icon="warning", default=messagebox.NO, parent=self):
                return None
        elif not messagebox.askyesno(JSON_TITLE, change + CONFIRM_TAIL, icon="warning",
                                     default=messagebox.NO, parent=self):
            return None
        try:
            changed = WJ.apply_edit(self.world, e, text)
        except Exception as ex:
            messagebox.showerror(JSON_TITLE, str(ex), parent=self)
            return None
        self.ctx.mark_world_dirty("Edited %s JSON: %s %s" % (e.kind, e.obj.label, e.prop.path))
        return changed

    def refresh(self):
        self.rebuild()
