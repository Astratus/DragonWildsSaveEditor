"""Containers sub-tab of the World tab (EXPERIMENTAL): chests and other storage in the focused world.

Viewing is always allowed. Edits (stack counts, repair, remove, add from the catalog) need
Options > Enable experimental world edits (ctx.experimental_enabled). They go through
dragonwilds_save_editor.containers, change ctx.world in memory only and call
ctx.mark_world_dirty(); the world is written by World Save as usual. Only the container's
JsonInventory string is replaced: ownership, lock and loot-state fields are never touched.
"""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .. import containers as dw_containers

TITLE = "Containers (experimental)"
KIND_FILTERS = (("All", None), ("Built storage", "built"), ("Loot chests", "loot"),
                ("Stations (read-only)", "station"))
NOTE = ("Chests and other storage in the focused world. Viewing is always allowed; editing needs "
        "Options > Enable experimental world edits. Edits stay in memory until you save the world. "
        "Ownership and lock settings are never changed. Untested in game.")
LOOT_NOTE = ("Loot chest: the game may reset or refill it when it respawns, and may ignore or drop "
             "items you add (AllowAdds is false; its meaning is unknown).")


def _hidden_kind(item):
    return bool(item.get("retired") or item.get("placeholder_name") or item.get("derived_name"))


def _view_kept(ctx):
    """True after an edit, an "allow saving anyway" or a new file written elsewhere: the same
    world is still in memory, so open dialogs stay open."""
    kept = getattr(ctx, "world_view_kept", None)
    return kept() if kept is not None else getattr(ctx, "world_event", None) == "edit"


class ContainersFrame(ttk.Frame):
    def __init__(self, master, ctx):
        super().__init__(master, padding=6)
        self.ctx = ctx
        self._containers = {}     # iid -> Container
        self._dialog = None       # the open AddItemDialog, if any
        self._loot_confirmed = False   # loot-chest warning accepted (once per session)
        self._build()
        ctx.on_world_change(self.refresh)
        try:
            ctx.experimental_enabled.trace_add("write", lambda *a: self._update_buttons())
        except Exception:
            pass
        self.refresh()

    # ---- layout ---------------------------------------------------------------------
    def _build(self):
        ttk.Label(self, text=NOTE, wraplength=980, justify="left").pack(fill="x", pady=(0, 4))
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Label(bar, text="Search:").pack(side="left")
        self.search_var = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.search_var, width=30)
        e.pack(side="left", padx=4)
        self.search_var.trace_add("write", lambda *a: self.apply_filter())
        ttk.Label(bar, text="Show:").pack(side="left", padx=(8, 0))
        self.kind_var = tk.StringVar(value=KIND_FILTERS[0][0])
        cb = ttk.Combobox(bar, textvariable=self.kind_var, state="readonly", width=20,
                          values=[k for k, _ in KIND_FILTERS])
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda ev: self.apply_filter())
        self.hide_empty_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Hide empty", variable=self.hide_empty_var,
                        command=self.apply_filter).pack(side="left", padx=4)
        self.count_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.count_var).pack(side="left", padx=8)

        panes = ttk.PanedWindow(self, orient="vertical")
        panes.pack(fill="both", expand=True, pady=(4, 0))
        top = ttk.Frame(panes)
        bottom = ttk.Frame(panes)
        panes.add(top, weight=1)
        panes.add(bottom, weight=1)
        self.tree = self._tree(top, ("name", "kind", "items", "location", "level", "note"),
                               ("Container", "Kind", "Items / known slots", "Location (x, y, z)", "Level", "Note"),
                               (220, 100, 120, 170, 170, 200), "browse")
        self.tree.tag_configure("readonly", foreground="#8a8a8a")
        self.tree.bind("<<TreeviewSelect>>", lambda ev: self._fill_items())

        b = ttk.Frame(bottom)
        b.pack(fill="x", pady=(4, 2))
        self.buttons = {}
        for key, text, cmd in (("count", "Set count...", self.set_count),
                               ("repair", "Repair selected", self.repair_selected),
                               ("repair_all", "Repair all", self.repair_all),
                               ("remove", "Remove...", self.remove_selected),
                               ("add", "Add item...", self.add_item_dialog)):
            btn = ttk.Button(b, text=text, command=cmd)
            btn.pack(side="left", padx=(0, 4))
            self.buttons[key] = btn
        self.edit_note = tk.StringVar()
        note = ttk.Label(bottom, textvariable=self.edit_note, foreground="#8a1c1c", justify="left")
        note.pack(fill="x", pady=(0, 2))
        note.bind("<Configure>", lambda ev: note.configure(wraplength=max(200, ev.width - 8)))
        self.items = self._tree(bottom, ("slot", "item", "category", "qty", "max", "id"),
                                ("Slot", "Item", "Category", "Qty/Durability", "Max", "Item ID"),
                                (50, 260, 110, 110, 70, 200), "extended")
        self.items.tag_configure("damaged", background="#ffe0b0")
        self.items.tag_configure("overstack", background="#ffb0b0")
        # Shortcuts do nothing while editing is off (the note under the buttons says why).
        self.items.bind("<Double-1>", lambda ev: self.set_count() if self._can_edit() else None)
        self.items.bind("<Delete>", lambda ev: self.remove_selected() if self._can_edit() else None)

    def _tree(self, parent, cols, heads, widths, mode):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=8, selectmode=mode)
        for c, h, w in zip(cols, heads, widths):
            tree.heading(c, text=h)
            tree.column(c, width=w, anchor="w", stretch=(c == cols[-1]))
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=ys.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return tree

    # ---- data -------------------------------------------------------------------------
    @property
    def game(self):
        return self.ctx.game

    def refresh(self):
        """Re-read the containers from ctx.world (after load, save, revert or any edit)."""
        if self._dialog is not None and not _view_kept(self.ctx):
            self._dialog.destroy()      # the world it was opened for is gone
        keep = self.selected_container()
        keep_key = keep.key if keep is not None else None
        self._all = []
        self._error = None
        if self.ctx.world is not None:
            try:
                self._all = dw_containers.list_containers(self.ctx.world)
            except Exception as e:   # fail soft: the rest of the World tab still works
                self._error = str(e)
        self.apply_filter(keep_key)

    def apply_filter(self, keep_key=None):
        if keep_key is None:
            cur = self.selected_container()
            keep_key = cur.key if cur is not None else None
        kind = dict(KIND_FILTERS).get(self.kind_var.get())
        text = self.search_var.get().strip()
        self.tree.delete(*self.tree.get_children())
        self._containers = {}
        shown = 0
        for i, c in enumerate(getattr(self, "_all", [])):
            if kind and c.kind != kind:
                continue
            if self.hide_empty_var.get() and not c.item_count:
                continue
            if text and not c.text_matches(text, self.game):
                continue
            iid = "c%d" % i
            note = c.read_only_reason or ("AllowAdds false" if c.allow_adds is False else "")
            self.tree.insert("", "end", iid=iid, tags=() if c.editable else ("readonly",), values=(
                c.label, dw_containers.KIND_LABELS.get(c.kind, c.kind),
                "%d/%d" % (c.item_count, c.capacity), dw_containers.format_location(c.location),
                c.level, note))
            self._containers[iid] = c
            shown += 1
            if c.key == keep_key:
                self.tree.selection_set(iid)
                self.tree.see(iid)
        if self.ctx.world is None:
            self.count_var.set("No world loaded.")
        elif self._error:
            self.count_var.set("Could not read containers: %s" % self._error)
        else:
            self.count_var.set("%d of %d container(s)" % (shown, len(self._all)))
        self._fill_items()

    def selected_container(self):
        sel = self.tree.selection() if hasattr(self, "tree") else ()
        return self._containers.get(sel[0]) if sel else None

    def select(self, key):
        """Select the container with this key (clearing filters if needed). Returns it or None."""
        for iid, c in self._containers.items():
            if c.key == key:
                self.tree.selection_set(iid)
                self._fill_items()
                return c
        self.search_var.set("")
        self.kind_var.set(KIND_FILTERS[0][0])
        self.hide_empty_var.set(False)
        self.apply_filter(key)
        return self.selected_container()

    def _fill_items(self):
        self.items.delete(*self.items.get_children())
        c = self.selected_container()
        if c is not None:
            for slot, it in c.slots():
                cat = self.game.items_by_id.get(it.get("ItemData"), {})
                tags = []
                if "Durability" in it:
                    mx = cat.get("max_durability")
                    qty = "%s/%s" % (it["Durability"], mx or "?")
                    if mx and it["Durability"] < mx:
                        tags.append("damaged")
                else:
                    mx = cat.get("max_stack")
                    n = it.get("Count", 1)
                    qty = "x%s" % n
                    if mx and n > mx:
                        tags.append("overstack")
                self.items.insert("", "end", iid="s%d" % slot, tags=tags, values=(
                    slot, self.game.item_name(it.get("ItemData", "")), cat.get("category", "?"),
                    qty, mx or "", it.get("ItemData", "")))
        self._update_buttons()

    def _can_edit(self):
        c = self.selected_container()
        return bool(self.ctx.experimental_enabled.get()) and c is not None and c.editable

    def container_by_key(self, key):
        return next((c for c in getattr(self, "_all", []) if c.key == key), None)

    def _update_buttons(self):
        c = self.selected_container()
        enabled = bool(self.ctx.experimental_enabled.get())
        can = self._can_edit()
        for btn in self.buttons.values():
            btn.state(["!disabled"] if can else ["disabled"])
        if c is None:
            self.edit_note.set("")
        elif not c.editable:
            self.edit_note.set("Read-only: %s." % c.read_only_reason)
        elif not enabled:
            self.edit_note.set("Viewing only. Enable Options > Enable experimental world edits to edit.")
        elif c.kind == "loot":
            self.edit_note.set(LOOT_NOTE)
        else:
            self.edit_note.set("")

    def _selected_slots(self):
        return [int(i[1:]) for i in self.items.selection()]

    # ---- edits (in memory) --------------------------------------------------------------
    def _editable(self, key=None):
        """The selected container (or the one with this key) if editing is allowed, else None
        (with a message). The first loot-chest edit of a session asks for confirmation."""
        c = self.selected_container() if key is None else self.container_by_key(key)
        if c is None:
            messagebox.showinfo(TITLE, "Select a container first." if key is None else
                                "That container is no longer in the focused world.", parent=self)
            return None
        if not self.ctx.experimental_enabled.get():
            messagebox.showinfo(TITLE, "Container edits are experimental. Turn on Options > Enable "
                                "experimental world edits first.", parent=self)
            return None
        if not c.editable:
            messagebox.showinfo(TITLE, "%s is read-only: %s." % (c.label, c.read_only_reason), parent=self)
            return None
        if c.kind == "loot" and not self._loot_confirmed:
            if not messagebox.askyesno(TITLE, "Edit a loot chest?\n\n%s\n\nThis is asked once per "
                                       "session." % LOOT_NOTE, icon="warning", default=messagebox.NO,
                                       parent=self):
                return None
            self._loot_confirmed = True
        return c

    def _where(self, c):
        loc = dw_containers.format_location(c.location)
        return "%s%s" % (c.label, " at %s" % loc if loc else "")

    def _done(self, c, msg):
        self.ctx.mark_world_dirty("%s: %s" % (self._where(c), msg))   # listeners refresh this frame

    def set_count(self, slot=None, n=None):
        c = self._editable()
        if c is None:
            return None
        if slot is None:
            slots = self._selected_slots()
            if not slots:
                messagebox.showinfo(TITLE, "Select an item first.", parent=self)
                return None
            slot = slots[0]
        it = c.entry(slot)
        name = self.game.item_name(it.get("ItemData", ""))
        if "Durability" in it and "Count" not in it:
            messagebox.showinfo(TITLE, "%s uses durability, not a count. Use Repair instead." % name, parent=self)
            return None
        mx = self.game.items_by_id.get(it.get("ItemData"), {}).get("max_stack")
        cur = it.get("Count", 1)
        if n is None:
            n = simpledialog.askinteger(TITLE, "%s (slot %d)\nMax stack: %s\n\nNew count:"
                                        % (name, slot, mx or "unknown"), initialvalue=cur, minvalue=1,
                                        maxvalue=mx or None, parent=self)
            if n is None or n == cur:
                return None
        try:
            c.set_count(slot, n, self.game)
        except ValueError as e:
            messagebox.showerror(TITLE, str(e).split(" Pass --allow-overstack")[0], parent=self)
            return None
        self._done(c, "slot %d %s -> x%d" % (slot, name, n))
        return n

    def repair_selected(self):
        c = self._editable()
        if c is None:
            return None
        return self._repair(c, set(self._selected_slots()) or None)

    def repair_all(self):
        c = self._editable()
        if c is None:
            return None
        return self._repair(c, None)

    def _repair(self, c, slots):
        try:
            fixed = c.repair(self.game, slots)
        except ValueError as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        if not fixed:
            messagebox.showinfo(TITLE, "Nothing there needs repair.", parent=self)
            return []
        self._done(c, "repaired %s" % ", ".join(name for _, name, _, _ in fixed))
        return fixed

    def remove_selected(self, slots=None, confirm=True):
        c = self._editable()
        if c is None:
            return None
        slots = slots if slots is not None else self._selected_slots()
        if not slots:
            messagebox.showinfo(TITLE, "Select an item first.", parent=self)
            return None
        names = ["  slot %d: %s" % (s, self.game.item_name(c.entry(s).get("ItemData", ""))) for s in slots]
        if confirm and not messagebox.askyesno(
                TITLE, "Remove %d item(s) from %s?\n\n%s" % (len(slots), self._where(c), "\n".join(names)),
                icon="warning", parent=self):
            return None
        for s in slots:
            c.remove(s)
        self._done(c, "removed %d item(s)" % len(slots))
        return slots

    def add_item(self, query, count=None, slot=None, key=None):
        """Add a catalog item (name or ID) to the container with this key (default: the selected
        one). Returns the slot or None."""
        c = self._editable(key)
        if c is None:
            return None
        try:
            used, item = c.add_item(self.game, query, count=count, slot=slot)
        except LookupError:
            messagebox.showerror(TITLE, "That item could not be found in the catalog.", parent=self)
            return None
        except ValueError as e:
            messagebox.showerror(TITLE, str(e).split(" Pass --allow-overstack")[0], parent=self)
            return None
        n = 1 if item.get("max_durability") or count is None else count
        self._done(c, "added %d x %s to slot %d" % (n, item["name"], used))
        return used

    def add_item_dialog(self):
        c = self._editable()
        if c is None:
            return None
        if not c.free_slots():
            messagebox.showinfo(TITLE, "%s has no free slot within the %d slots known to exist."
                                % (c.label, c.capacity), parent=self)
            return None
        if self._dialog is not None:
            self._dialog.destroy()
        self._dialog = AddItemDialog(self, c)
        return self._dialog


class AddItemDialog(tk.Toplevel):
    """Pick a catalog item and a count, then add it to the container (in memory)."""

    def __init__(self, frame, container):
        super().__init__(frame)
        self.frame = frame
        self.key = container.key      # the target is fixed when the dialog opens
        self.title("Add item to %s" % container.label)
        self.transient(frame.winfo_toplevel())
        game = frame.game
        self._items = [it for it in game.items if not _hidden_kind(it)]
        self._items.sort(key=lambda it: game.item_name(it["id"]).lower())
        top = ttk.Frame(self, padding=8)
        top.pack(fill="both", expand=True)
        ttk.Label(top, text="Search:").grid(row=0, column=0, sticky="w")
        self.search_var = tk.StringVar()
        e = ttk.Entry(top, textvariable=self.search_var, width=40)
        e.grid(row=0, column=1, sticky="we", padx=4)
        self.search_var.trace_add("write", lambda *a: self._filter())
        self.listbox = tk.Listbox(top, height=16, width=60, exportselection=False)
        self.listbox.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=4)
        self.listbox.bind("<<ListboxSelect>>", lambda ev: self._on_select())
        self.listbox.bind("<Double-1>", lambda ev: self._ok())
        row = ttk.Frame(top)
        row.grid(row=2, column=0, columnspan=2, sticky="we")
        ttk.Label(row, text="Count:").pack(side="left")
        self.count_var = tk.StringVar(value="1")
        self.spin = ttk.Spinbox(row, from_=1, to=1, textvariable=self.count_var, width=8)
        self.spin.pack(side="left", padx=4)
        self.note = ttk.Label(row, text="", foreground="#666")
        self.note.pack(side="left", padx=8)
        ttk.Button(row, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(row, text="Add", command=self._ok).pack(side="right", padx=4)
        top.rowconfigure(1, weight=1)
        top.columnconfigure(1, weight=1)
        self._shown = []
        self._filter()
        e.focus_set()
        try:
            self.grab_set()           # modal: the main window can't change underneath it
        except tk.TclError:           # not viewable yet (e.g. hidden test root)
            pass

    def destroy(self):
        if getattr(self.frame, "_dialog", None) is self:
            self.frame._dialog = None
        super().destroy()

    @staticmethod
    def max_count(it):
        """The largest count allowed: 1 for gear and for items without a known stack size."""
        if it is None or it.get("max_durability"):
            return 1
        return it.get("max_stack") or 1

    def _filter(self):
        t = self.search_var.get().strip().lower()
        game = self.frame.game
        self._shown = [it for it in self._items
                       if not t or t in game.item_name(it["id"]).lower() or t == it["id"].lower()][:500]
        self.listbox.delete(0, "end")
        for it in self._shown:
            self.listbox.insert("end", "%s  (%s)" % (game.item_name(it["id"]), it["category"]))
        self._on_select()

    def _selected(self):
        sel = self.listbox.curselection()
        return self._shown[sel[0]] if sel else None

    def _on_select(self):
        it = self._selected()
        if it is None or it.get("max_durability"):
            self.count_var.set("1")
            self.spin.configure(state="disabled", to=1)
            self.note.configure(text="Gear: added at full durability." if it else "")
        else:
            mx = self.max_count(it)
            self.spin.configure(state="normal", to=mx)
            self.note.configure(text="Stacks to %d." % mx if it.get("max_stack")
                                else "Stack size unknown: one at a time.")

    def _ok(self):
        it = self._selected()
        if it is None:
            return None
        try:
            n = int(self.count_var.get())
        except ValueError:
            messagebox.showerror(TITLE, "Count must be a whole number.", parent=self)
            return None
        mx = self.max_count(it)
        if not 1 <= n <= mx:
            messagebox.showerror(TITLE, "Count must be between 1 and %d for this item." % mx, parent=self)
            return None
        slot = self.frame.add_item(it["id"], count=None if it.get("max_durability") else n, key=self.key)
        if slot is not None:
            self.destroy()
        return slot
