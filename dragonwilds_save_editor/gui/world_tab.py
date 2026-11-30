"""World tab (EXPERIMENTAL): view and edit the app's FOCUSED world save (ctx.world).

The world is picked in the toolbar's World row (switch/Open/Save/Revert live there). This tab
edits ctx.world in memory and calls ctx.mark_world_dirty(); redraws come from
ctx.on_world_change. "Save world" here and the toolbar's Save both go through
ctx.write_world() -> dw_spud.WorldFile.save(): refuse while the game runs (unless confirmed),
snapshot ALL character + world saves to <editor backups folder>/pre-world-edit_*, back up the .sav as
<file>.<stamp>.pyedit.bak, write a temp file, re-parse and verify it, then replace.
World saves are NOT part of ctx.write(); the character Save button never touches them.
"""

import json
import os
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .context import list_worlds, spud_cache_question  # noqa: F401
from .world_settings_panel import WorldSettingsPanel
from .world_advanced import AdvancedBrowser, EmbeddedJsonView
from .. import lodestones as dw_lodestones
from .. import ownership as dw_owner
from .. import save as dw_save
from .. import spud as dw_spud

TITLE = "World save (experimental)"
BANNER = ("EXPERIMENTAL. World saves are binary and only partly understood. What these edits do "
          "in game (e.g. whether a boss respawns) is UNKNOWN. Edits stay in memory until you press "
          "\"Save world\"; saving first snapshots every character and world save, then backs up "
          "this .sav. Close the game first.")
CONFIRM_TAIL = ("\n\nThis is EXPERIMENTAL: the file stays structurally valid, but the in-game "
                "effect is unknown and the game may ignore, undo or misread it.\n\n"
                "Nothing is written yet. When you press \"Save world\", ALL character and world "
                "saves are snapshotted to the editor's backups folder (pre-world-edit_*) first, and this .sav gets "
                "its own .pyedit.bak.")


LODE_NOTE = ("Activated = listed in this world's fast-travel registry (L_World GameplayObjectRegistry."
             "Lodestones). Only the 4 fixed world lodestones can be activated/removed here. "
             "Player-built lodestones are shown read-only (grey): build/demolish them in game.")
OWNER_NOTE = ("Who owns this world (account-level player ID) and which characters own its chests, "
              "personal chests and bed claims. Read-only, apart from the experimental local copy, which "
              "needs Options > Enable experimental world edits and always writes a NEW world file. "
              "Switching a world between Standard and Custom difficulty is NOT offered: why it breaks "
              "ownership is not established (see docs/research/world_ownership.md).")
OTHER_WORLDS_LIMIT = 20   # other worlds parsed for player-ID suggestions / account lookup
_BRIEF_CACHE = {}         # (path, mtime, size) -> ownership.world_brief()
# Sub-tab labels. "(experimental)" marks the sub-tabs whose edits need Options > Enable
# experimental world edits. The older boss, progress-tag and lodestone edits are not gated (each
# asks for confirmation; their buttons say "experimental"), and the Ownership view is read-only
# apart from its gated local-copy button.
TAB_SETTINGS = "Settings (experimental)"
TAB_OWNERSHIP = "Ownership"
TAB_CONTAINERS = "Containers (experimental)"
TAB_BOSSES = "Defeated bosses"
TAB_TAGS = "Progress tags"
TAB_LODESTONES = "Lodestones"
TAB_CACHED = "Cached characters"
TAB_FIND = "Find objects"
TAB_ADVANCED = "Advanced browser (experimental)"
TAB_JSON = "Stations / weather / events (experimental)"
SUBTAB_ORDER = (TAB_SETTINGS, TAB_OWNERSHIP, TAB_CONTAINERS, TAB_BOSSES, TAB_TAGS, TAB_LODESTONES,
                TAB_CACHED, TAB_FIND, TAB_ADVANCED, TAB_JSON)
TEMPLE_ID = "5E74232B4126EDE0BAEFF9856FFD03C6"   # starting stone (lodestones.json)
SPUD_CACHE_DIR = dw_spud.SPUD_CACHE_DIR


def spud_cache_files(folder=None):
    """Entries in Saved\\SpudCache (read-only check; see dw_spud.spud_cache_files)."""
    return dw_spud.spud_cache_files(folder or SPUD_CACHE_DIR)


def _fmt_value(p, max_raw=32):
    """Short display text for a dw_spud Property."""
    if p.type == 40:
        return p.value or "(none)"
    d = p.as_dict(max_raw)
    v = d.get("value")
    if v is None:
        return "%d bytes: %s%s" % (d["size"], d.get("raw", ""), "..." if d.get("raw_truncated") else "")
    text = repr(v) if isinstance(v, str) else str(v)
    return text if len(text) <= 200 else text[:200] + "..."


def _tag_ints(world):
    """{tag: value as int32} of the world's TaggedWorldProgressValues."""
    return {e["tag"]: e["int"] for e in world.tagged_values()}


class _LocalCopyDialog(tk.Toplevel):
    """Asks for the local copy's player ID, previous owner, file name and world name.
    .result = (player_id, previous_owner_guid or "", file_name, world_name, clear_password) or None."""

    def __init__(self, parent, char_name, char_guid, suggestions, chars, file_name, world_name):
        super().__init__(parent)
        self.title("Make a local copy (experimental)")
        self.transient(parent.winfo_toplevel())
        self.result = None
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="New owner: %s (%s)" % (char_name, char_guid)).grid(row=0, column=0, columnspan=2,
                                                                          sticky="w", pady=(0, 6))
        ttk.Label(f, text="Your player ID (shown in the game's settings;\nsuggestions come from your other "
                          "worlds):").grid(row=1, column=0, sticky="w")
        self.pid = tk.StringVar(value=suggestions[0] if suggestions else "")
        ttk.Combobox(f, textvariable=self.pid, values=suggestions, width=40).grid(row=1, column=1, sticky="we")
        ttk.Label(f, text="Give the open character the objects of:").grid(row=2, column=0, sticky="w")
        self._owners = [("(nobody: only change the world owner)", "")] + [
            ("%s (%s)" % (c["name"] or "unknown", c["guid"]), c["guid"]) for c in chars]
        self.prev = tk.StringVar(value=self._owners[0][0])
        ttk.Combobox(f, textvariable=self.prev, values=[a for a, _ in self._owners], state="readonly",
                     width=60).grid(row=2, column=1, sticky="we")
        ttk.Label(f, text="New file name (.sav):").grid(row=3, column=0, sticky="w")
        self.fname = tk.StringVar(value=file_name)
        ttk.Entry(f, textvariable=self.fname, width=40).grid(row=3, column=1, sticky="we")
        ttk.Label(f, text="World name in game:").grid(row=4, column=0, sticky="w")
        self.wname = tk.StringVar(value=world_name)
        ttk.Entry(f, textvariable=self.wname, width=40).grid(row=4, column=1, sticky="we")
        self.clear_pw = tk.BooleanVar(master=self, value=True)
        ttk.Checkbutton(f, text="Clear the session password", variable=self.clear_pw).grid(
            row=5, column=1, sticky="w")
        b = ttk.Frame(f)
        b.grid(row=6, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Continue...", command=self._ok).pack(side="right")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right", padx=4)
        self.grab_set()
        self.wait_window(self)

    def _ok(self):
        if not self.pid.get().strip():
            messagebox.showerror(TITLE, "Enter your player ID.", parent=self)
            return
        prev = dict(self._owners).get(self.prev.get(), "")
        self.result = (self.pid.get().strip(), prev, self.fname.get().strip(), self.wname.get().strip(),
                       bool(self.clear_pw.get()))
        self.destroy()


class WorldTab(ttk.Frame):
    uses_ctx_world = True   # edits ctx.world (the toolbar's focused world), never its own copy

    def __init__(self, master, ctx, folder=None):   # folder: kept for compatibility, unused
        super().__init__(master)
        self.ctx = ctx
        self.spud_dir = SPUD_CACHE_DIR   # only ever listed, never written
        self.state_var = tk.StringVar(value="No world loaded.")
        self._build()
        ctx.on_world_change(self._fill)
        flag = getattr(ctx, "experimental_enabled", None)
        if hasattr(flag, "trace_add"):   # Options > Enable experimental world edits
            flag.trace_add("write", lambda *a: self._fill_ownership() or self._update_buttons())
        self._fill()

    @property
    def world(self):
        return self.ctx.world

    # ---- layout -----------------------------------------------------------------
    def _build(self):
        ttk.Label(self, text=BANNER, wraplength=1000, justify="left", background="#fde7e9",
                  foreground="#8a1c1c", padding=(8, 6)).pack(fill="x", padx=6, pady=(6, 2))

        bar = ttk.Frame(self, padding=(6, 4))
        bar.pack(fill="x")
        ttk.Label(bar, text="Editing the focused world. Pick, open or revert it in the World row "
                            "at the top of the window.").pack(side="left")
        self.btn_save = ttk.Button(bar, text="Save world", command=self.save_world)
        self.btn_save.pack(side="right")
        self.btn_discard = ttk.Button(bar, text="Discard edits", command=self.discard)
        self.btn_discard.pack(side="right", padx=4)

        ttk.Label(self, textvariable=self.state_var, padding=(8, 0), foreground="#1a4d8f").pack(fill="x")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.nb = nb

        # Defeated bosses
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=TAB_BOSSES)
        self.boss_list = tk.Listbox(f, height=8, exportselection=False)
        self.boss_list.pack(fill="both", expand=True)
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(6, 0))
        self.btn_rm_boss = ttk.Button(b, text="Remove selected boss (experimental)...",
                                      command=self.remove_boss)
        self.btn_rm_boss.pack(side="left")
        ttk.Label(f, text="World hooks triggered (read-only):").pack(anchor="w", pady=(10, 0))
        self.hook_list = tk.Listbox(f, height=5)
        self.hook_list.pack(fill="both", expand=True)

        # Progress tags
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=TAB_TAGS)
        self.tag_tree = self._tree(f, ("tag", "int", "float", "raw"),
                                   ("Tag (TaggedWorldProgressValues)", "As int32", "As float", "Raw bytes"),
                                   (380, 90, 120, 100))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(6, 0))
        self.btn_set_tag = ttk.Button(b, text="Set value of selected tag (experimental)...",
                                      command=self.set_tag)
        self.btn_set_tag.pack(side="left")
        ttk.Label(b, text="  Whether the game reads these 4 bytes as an int or a float is unknown; "
                          "values are written as int32.").pack(side="left")

        # Lodestones
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=TAB_LODESTONES)
        ttk.Label(f, text=LODE_NOTE, wraplength=980, justify="left").pack(fill="x", pady=(0, 4))
        self.lode_tree = self._tree(f, ("name", "area", "kind", "active", "note"),
                                    ("Lodestone", "Area", "Kind", "Active", "Note"),
                                    (200, 230, 70, 60, 300), height=8)
        self.lode_tree.tag_configure("readonly", foreground="#8a8a8a")
        self.lode_tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(6, 0))
        self.btn_lode_on = ttk.Button(b, text="Activate selected (experimental)...",
                                      command=self.activate_lodestone)
        self.btn_lode_on.pack(side="left")
        self.btn_lode_off = ttk.Button(b, text="Remove selected (experimental)...",
                                       command=self.remove_lodestone)
        self.btn_lode_off.pack(side="left", padx=4)
        self.lode_status = tk.StringVar()
        ttk.Label(b, textvariable=self.lode_status).pack(side="left", padx=8)
        self._lode_rows = {}

        # Ownership (read-only view + experimental local copy)
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=TAB_OWNERSHIP)
        ttk.Label(f, text=OWNER_NOTE, wraplength=980, justify="left").pack(fill="x", pady=(0, 4))
        self.owner_text = tk.Text(f, height=11, wrap="word")
        self.owner_text.pack(fill="x")
        self.owner_text.config(state="disabled")
        self.owner_tree = self._tree(f, ("name", "guid", "containers", "personal", "beds"),
                                     ("Character", "Character GUID", "Containers owned", "Personal chests",
                                      "Bed claims"), (180, 290, 120, 110, 90), height=6)
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(6, 0))
        self.btn_local = ttk.Button(b, text="Make a local copy for the open character (experimental)...",
                                    command=self.make_local_copy)
        self.btn_local.pack(side="left")
        self.owner_status = tk.StringVar()
        ttk.Label(b, textvariable=self.owner_status).pack(side="left", padx=8)
        # Containers (chests and other storage; its own module and refresh)
        try:
            from .containers_tab import ContainersFrame
            self.containers = ContainersFrame(nb, self.ctx)
        except Exception as e:   # fail soft: the rest of the World tab still works
            self.containers = ttk.Label(nb, text="The Containers view could not be loaded: %s" % e)
        nb.add(self.containers, text=TAB_CONTAINERS)

        # Cached characters
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=TAB_CACHED)
        top = ttk.Frame(f)
        top.pack(fill="both", expand=True)
        self.char_tree = self._tree(top, ("name", "guid", "size"), ("Name", "Character GUID", "State size"),
                                    (200, 300, 100), height=5)
        self.char_tree.bind("<<TreeviewSelect>>", lambda e: self._show_char())
        self.char_text = tk.Text(f, height=16, wrap="none")
        self.char_text.pack(fill="both", expand=True, pady=(6, 0))
        self.char_text.config(state="disabled")

        # Object finder (diagnostics)
        f = ttk.Frame(nb, padding=6)
        nb.add(f, text=TAB_FIND)
        b = ttk.Frame(f)
        b.pack(fill="x")
        ttk.Label(b, text="Class contains:").pack(side="left")
        self.find_var = tk.StringVar()
        e = ttk.Entry(b, textvariable=self.find_var, width=40)
        e.pack(side="left", padx=4)
        e.bind("<Return>", lambda ev: self.find())
        ttk.Button(b, text="Find", command=self.find).pack(side="left")
        self.find_count = tk.StringVar()
        ttk.Label(b, textvariable=self.find_count).pack(side="left", padx=8)
        self.obj_tree = self._tree(f, ("type", "value"), ("Type", "Value"), (110, 500), show="tree headings")
        self.obj_tree.column("#0", width=420)
        self.obj_tree.heading("#0", text="Object / property")

        # World settings (name, password, crossplay, clock, difficulty): its own module.
        self.settings_panel = WorldSettingsPanel(nb, self.ctx)
        nb.add(self.settings_panel, text=TAB_SETTINGS)
        # Advanced views (read-only unless Options > Enable experimental world edits is on)
        self.advanced = AdvancedBrowser(nb, self.ctx)
        nb.add(self.advanced, text=TAB_ADVANCED)
        self.json_view = EmbeddedJsonView(nb, self.ctx)
        nb.add(self.json_view, text=TAB_JSON)

        # Display order (the widgets above are built in dependency order).
        by_text = {nb.tab(t, "text"): t for t in nb.tabs()}
        for pos, text in enumerate(t for t in SUBTAB_ORDER if t in by_text):
            nb.insert(pos, by_text[text])
        nb.select(0)

        self._update_buttons()

    def _tree(self, parent, cols, heads, widths, height=12, show="headings"):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=cols, show=show, height=height, selectmode="browse")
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

    # ---- loading ------------------------------------------------------------------
    def refresh(self):
        """Tab contract: redraw from the focused world (the character save is only read)."""
        self._fill()

    def discard(self):
        """Drop unsaved edits by reloading the focused world from disk (asks first)."""
        w = self.world
        if w is None or not w.dirty:
            return False
        if not messagebox.askyesno(TITLE, "Discard %d unsaved world edit(s)?" % len(self.ctx.world_changes()),
                                   icon="warning", default=messagebox.NO, parent=self):
            return False
        try:
            self.ctx.reload_world()
        except Exception as e:  # format errors must fail soft
            messagebox.showerror(TITLE, "Could not reload %s:\n\n%s" % (w.path, e), parent=self)
            return False
        return True

    # ---- display ---------------------------------------------------------------------
    def _update_buttons(self):
        w = self.world
        has_wpm = w is not None and w.progress_manager() is not None

        def st(btn, on):
            btn.state(["!disabled"] if on else ["disabled"])
        st(self.btn_save, w is not None and w.dirty and not getattr(self.ctx, "world_read_only", False))
        st(self.btn_discard, w is not None and w.dirty)
        st(self.btn_rm_boss, has_wpm and bool(self._safe(w.defeated_bosses)))
        st(self.btn_set_tag, has_wpm and bool(self._safe(w.tagged_values)))
        st(self.btn_local, w is not None and self.ctx.experimental_enabled.get())
        row = self._selected_lodestone()
        editable = w is not None and row is not None and row["editable"]
        st(self.btn_lode_on, editable and not row["registered"])
        st(self.btn_lode_off, editable and row["registered"])

    @staticmethod
    def _safe(fn):
        try:
            return fn()
        except Exception:   # undecodable/missing progress records: treat as empty
            return None

    def _fill(self):
        w = self.world
        for lb in (self.boss_list, self.hook_list):
            lb.delete(0, "end")
        for t in (self.tag_tree, self.char_tree, self.obj_tree):
            t.delete(*t.get_children())
        self._set_char_text("")
        self._fill_lodestones()
        self._fill_ownership()
        if w is None:
            self.state_var.set("No world loaded. Pick one in the World row at the top of the window.")
            self._update_buttons()
            return
        try:
            bosses, hooks, tags = w.defeated_bosses(), w.world_hooks(), w.tagged_values()
            chars = w.cached_characters()
        except Exception as e:
            self.state_var.set("Could not decode world progress: %s" % e)
            self._update_buttons()
            return
        for n in bosses or []:
            self.boss_list.insert("end", n)
        if not bosses:
            self.boss_list.insert("end", "(no defeated bosses recorded)")
        for h in hooks:
            self.hook_list.insert("end", h)
        for i, e in enumerate(tags):
            self.tag_tree.insert("", "end", iid="t%d" % i,
                                 values=(e["tag"], e["int"], "%g" % e["float"], e["value"].hex()))
        self._chars = chars
        for i, c in enumerate(chars):
            self.char_tree.insert("", "end", iid="c%d" % i,
                                  values=(c["name"], c["guid"], "%d chars" % len(c["json"] or "")))
        state = "%s - %s: %d objects in %d levels" % (
            w.world_name() or "?", os.path.basename(w.path), w.object_count(), len(w.levels))
        if w.progress_manager() is None:
            state += " | no WorldProgressManager"
        if w.dirty:
            state += " | UNSAVED WORLD EDITS: " + "; ".join(self.ctx.world_changes())
        if getattr(self.ctx, "world_read_only", False):
            state += " | READ-ONLY (version warning, see the red banner)"
        self.state_var.set(state)
        self._update_buttons()

    def _fill_lodestones(self):
        self.lode_tree.delete(*self.lode_tree.get_children())
        self._lode_rows = {}
        self.lode_status.set("")
        if self.world is None:
            return
        try:
            rows = dw_lodestones.list_lodestones(self.world)
        except Exception as e:  # fail soft: the rest of the tab still works
            self.lode_status.set("Could not decode lodestones: %s" % e)
            return
        # Fixed (catalogued) stones first in catalog order, then the read-only rest.
        order = {c["id"]: i for i, c in enumerate(dw_lodestones.load_catalog()["lodestones"])}
        rows.sort(key=lambda r: (0, order[r["id"]]) if r["kind"] == "world" and r["id"] in order
                  else (1, r["registry_index"] if r["registry_index"] is not None else 1e9))
        nb = 0
        for r in rows:
            fixed = r["kind"] == "world" and r["id"] in order
            r["editable"] = fixed
            if fixed:
                note = "; ".join(r["issues"])
            elif r["kind"] == "built":
                nb += 1
                note = "build/demolish in game"
                r["name"] = "Built lodestone #%d" % nb
            else:
                note = "read-only; " + "; ".join(r["issues"])
            area = r["area"] or ("cell %s" % r["cell"] if r["cell"] else "")
            iid = "L" + r["id"]
            self.lode_tree.insert("", "end", iid=iid, tags=() if fixed else ("readonly",),
                                  values=(r["name"], area, "fixed" if fixed else r["kind"],
                                          "yes" if r["registered"] else "no", note))
            self._lode_rows[iid] = r
        s = dw_lodestones.summary(rows)
        self.lode_status.set("%d/%d fixed active, %d built" % (s["world_registered"], s["world_total"], s["built"]))

    def _selected_lodestone(self):
        sel = self.lode_tree.selection() if hasattr(self, "lode_tree") else ()
        return self._lode_rows.get(sel[0]) if sel else None

    def _pick_lodestone(self, lodestone_id):
        if lodestone_id is not None:
            row = self._lode_rows.get("L" + str(lodestone_id).upper())
            if row is None:
                messagebox.showerror(TITLE, "%s is not listed in this world." % lodestone_id, parent=self)
            return row
        row = self._selected_lodestone()
        if row is None:
            messagebox.showinfo(TITLE, "Select a lodestone first.", parent=self)
        return row

    def _gate_warning(self, row):
        """Text about the quest that gates the lodestone's area, or ''."""
        area = (row.get("area") or "").split(" / ")[0]
        try:
            from .. import map as dw_map
            from .. import questline as dw_questline
            a = dw_map.area(dw_map.load_map_data(), area)
            names = dw_questline.load().get("quest_names", {})
        except Exception:
            return ""
        qid = a.get("gated_by_quest") if a else None
        if not qid:
            return ""
        qname = names.get(qid, qid)
        save = self.ctx.save
        who = None
        if save is not None:
            try:
                who = save.root.get("meta_data", {}).get("char_name") or os.path.basename(save.path)
            except Exception:
                who = os.path.basename(save.path or "")
        state = None
        if save is not None:
            try:
                # read-only lookup (dw_questline.quest_state would setdefault QuestProgress)
                quests = save.progress.get("QuestProgress", {}).get("Quests", [])
                q = next((q for q in quests if q.get("QuestId") == qid), None)
                state = q.get("QuestState", 0) if q else 0
            except Exception:
                state = None
        head = ("%s is quest-gated by \"%s\" (%s confidence). Teleporting there skips that gate."
                % (area, qname, a.get("gate_confidence") or "?"))
        if state is None:
            return ("QUEST GATE: %s No character is open, so whether \"%s\" is started could not be "
                    "checked. Every character in this world gets the teleport." % (head, qname))
        if state == 0:
            return ("WARNING - QUEST GATE: %s The open character (%s) has NOT started \"%s\", so this "
                    "skips progression and may confuse the quest line. Every character in this world "
                    "gets the teleport." % (head, who, qname))
        return ("Quest gate: %s The open character (%s) has started \"%s\" (state %s), but every "
                "character in this world gets the teleport." % (head, who, qname, state))

    def _lode_common_warnings(self):
        files = spud_cache_files(self.spud_dir)
        if files:
            cache = ("The game keeps a working copy of the loaded world in Saved\\SpudCache (%d item(s) "
                     "there now%s). If the game is running or that cache is written back over the "
                     "world, this edit is lost. Close the game completely before saving. \"Save world\" "
                     "then offers to clear the cache by moving it into the snapshot (not deleting it)."
                     % (len(files), ", incl. L_World.lvl" if "L_World.lvl" in files else ""))
        else:
            cache = ("Saved\\SpudCache is empty. Keep the game closed until the world is saved so the "
                     "game's cache copy can't overwrite this edit.")
        return ("- The game must be CLOSED. \"Save world\" refuses while it runs.\n- " + cache +
                "\n- Nothing is written yet. \"Save world\" first snapshots ALL character and world "
                "saves to the editor's backups folder (pre-world-edit_*), backs up this .sav, then verifies the result.")

    def _lode_confirm(self, text):
        return messagebox.askyesno(TITLE, text, icon="warning", default=messagebox.NO, parent=self)

    def activate_lodestone(self, lodestone_id=None, confirm=True):
        if self.world is None:
            return None
        row = self._pick_lodestone(lodestone_id)
        if row is None:
            return None
        if not row.get("editable"):
            messagebox.showinfo(TITLE, "%s is read-only: build/demolish it in game." % row["name"], parent=self)
            return None
        if row["registered"]:
            messagebox.showinfo(TITLE, "%s is already active." % row["name"], parent=self)
            return False
        gate = self._gate_warning(row)
        text = ("Activate fixed lodestone \"%s\" (%s) in this world?\n\nEXPERIMENTAL: this adds it to the "
                "world's fast-travel list. That this is all the game needs is inferred, not observed; the "
                "stone itself may still look inactive." % (row["name"], row["area"]))
        if gate:
            text += "\n\n" + gate
        text += "\n\n" + self._lode_common_warnings()
        if confirm and not self._lode_confirm(text):
            return None
        try:
            changed = dw_lodestones.activate_lodestone(self.world, row["id"])
        except Exception as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        self.ctx.mark_world_dirty("Activated lodestone %s" % row["name"])
        return changed

    def remove_lodestone(self, lodestone_id=None, confirm=True):
        if self.world is None:
            return None
        row = self._pick_lodestone(lodestone_id)
        if row is None:
            return None
        if not row.get("editable"):
            messagebox.showinfo(TITLE, "%s is read-only: build/demolish it in game." % row["name"], parent=self)
            return None
        if not row["registered"]:
            messagebox.showinfo(TITLE, "%s is not active." % row["name"], parent=self)
            return False
        text = ("Remove fixed lodestone \"%s\" (%s) from this world's fast-travel list?\n\nEXPERIMENTAL: "
                "removing may undo itself. The game probably re-registers the stone when you next touch "
                "it, or as soon as its area loads." % (row["name"], row["area"]))
        if row["id"] == TEMPLE_ID:
            text += ("\n\nThis is the starting Temple of Saradomin lodestone; it is registered even in a "
                     "brand-new world, so removing it is probably pointless.")
        text += "\n\n" + self._lode_common_warnings()
        if confirm and not self._lode_confirm(text):
            return None
        try:
            changed = dw_lodestones.deactivate_lodestone(self.world, row["id"])
        except Exception as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        self.ctx.mark_world_dirty("Removed lodestone %s" % row["name"])
        return changed

    def _set_char_text(self, text):
        self.char_text.config(state="normal")
        self.char_text.delete("1.0", "end")
        self.char_text.insert("1.0", text)
        self.char_text.config(state="disabled")

    def _show_char(self):
        sel = self.char_tree.selection()
        if not sel:
            return
        c = self._chars[int(sel[0][1:])]
        text = json.dumps(c["state"], indent=2) if c["state"] is not None else (c["json"] or "")
        self._set_char_text(text)

    def find(self, limit=300):
        self.obj_tree.delete(*self.obj_tree.get_children())
        if self.world is None:
            return []
        objs = self.world.find_objects(self.find_var.get().strip())
        for i, o in enumerate(objs[:limit]):
            iid = self.obj_tree.insert("", "end", text="%s  [%s]" % (o.short_class, o.level.name),
                                       values=("spawned" if o.kind == "SPWN" else "placed", o.label))
            self._add_props(iid, o.block.props)
        self.find_count.set("%d object(s)%s" % (len(objs), " (first %d shown)" % limit if len(objs) > limit else ""))
        return objs

    def _add_props(self, parent, props):
        for p in props:
            iid = self.obj_tree.insert(parent, "end", text=p.path,
                                       values=(dw_spud.type_name(p.type), _fmt_value(p)))
            if p.component is not None:
                self._add_props(iid, p.component.props)

    # ---- ownership -------------------------------------------------------------------------
    def _set_owner_text(self, text):
        self.owner_text.config(state="normal")
        self.owner_text.delete("1.0", "end")
        self.owner_text.insert("1.0", text)
        self.owner_text.config(state="disabled")

    def _fill_ownership(self):
        self.owner_tree.delete(*self.owner_tree.get_children())
        self.owner_status.set("")
        w = self.world
        if w is None:
            self._set_owner_text("")
            return
        lines = []
        try:
            s = dw_owner.ownership_summary(w)
        except Exception as e:   # fail soft
            self._set_owner_text("Could not decode ownership: %s" % e)
            return
        o = s["owner"]
        lines.append("World owner (player ID): %s%s" % (
            o["owner_id"] if o["consistent"] else " / ".join(o["values"]) or "(none)",
            "" if o["consistent"] else "   <- the four owner fields DISAGREE"))
        for where, val in o["fields"]:
            lines.append("    %-46s %s" % (where, "(missing)" if val is None else val))
        ses, ident = s["session"], s["identity"]
        lines.append("Session privacy: %s   password: %s   crossplay: %s" % (
            ses["privacy"], {True: "set", False: "none", None: "?"}[ses["has_password"]], ses["crossplay"]))
        lines.append("World GUID: %s%s   slot name: %s" % (
            ident["guid"], "" if ident["guid"] == ident["cinf_guid"] else " (INFO/CINF: %s)" % ident["cinf_guid"],
            ident["slot_name"]))
        try:
            d = dw_owner.difficulty_info(w)
            custom = d["custom_settings"]
            lines.append("Difficulty (read-only): SurvivalDifficulty %s (INFO/CINF %s), HardcoreState %s, "
                         "custom settings: %s" % (
                             d["survival_difficulty"], d["cinf_survival_difficulty"], d["hardcore"],
                             "undecodable" if custom is None else
                             (", ".join("%s=%d" % (t, i) for t, i, _f in custom) or "none")))
            for issue in d["issues"]:
                lines.append("    PROBLEM: " + issue)
        except Exception as e:
            lines.append("Difficulty: could not decode (%s)" % e)
        self._set_owner_text("\n".join(lines))
        for i, c in enumerate(s["characters"]):
            self.owner_tree.insert("", "end", iid="o%d" % i, values=(
                c["name"] or "(unknown)", c["guid"], c["containers"], c["personal"], c["beds"]))
        if not self.ctx.experimental_enabled.get():
            self.owner_status.set("Enable Options > Enable experimental world edits to make a local copy.")

    def _open_character(self):
        """(guid, name) of the open character save, or (None, None)."""
        save = self.ctx.save
        if save is None:
            return None, None
        try:
            md = save.root.get("meta_data", {})
            return dw_owner.normalize_guid(md.get("char_guid")), md.get("char_name") or ""
        except Exception:
            return None, None

    def _other_worlds(self, limit=OTHER_WORLDS_LIMIT):
        """ownership.world_brief() of up to `limit` other worlds (newest first), cached by
        (mtime, size) so each file is parsed at most once while it is unchanged."""
        out = []
        cur = self.world.path if self.world is not None else None
        for p in self.ctx.list_worlds():
            if len(out) >= limit:
                break
            if cur and os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(cur)):
                continue
            try:
                st = os.stat(p)
                key = (os.path.normcase(os.path.abspath(p)), st.st_mtime, st.st_size)
                if key not in _BRIEF_CACHE:
                    _BRIEF_CACHE[key] = dw_owner.world_brief(dw_spud.WorldFile(p))
                out.append(_BRIEF_CACHE[key])
            except (OSError, ValueError, LookupError):   # unreadable or not a world: skip it
                continue
        return out

    @staticmethod
    def _free_name(folder, stem):
        name, n = stem, 2
        while os.path.exists(os.path.join(folder, name + ".sav")):
            name = "%s %d" % (stem, n)
            n += 1
        return name

    def make_local_copy(self, player_id=None, previous_owner=None, file_name=None, world_name=None,
                        clear_password=True, confirm=True):
        """EXPERIMENTAL: write a NEW world file that is a local world owned by player_id and the open
        character (ownership.make_local_copy). Needs Options > Enable experimental world edits.
        previous_owner: character GUID whose containers / personal chest / bed claim move to the
        open character, or "" for none. Returns the report dict, or None if nothing was written."""
        w = self.world
        if w is None:
            return None
        if not self.ctx.experimental_enabled.get():
            messagebox.showinfo(TITLE, "Turn on Options > Enable experimental world edits first.", parent=self)
            return None
        if self.ctx.world_read_only:
            messagebox.showwarning(
                TITLE, "This world is open read-only, so no copy was written.\n\n%s\n\nTo write anyway, use "
                "\"Allow saving anyway...\" in the red banner." % "\n\n".join(self.ctx.world_problems),
                parent=self)
            return None
        guid, cname = self._open_character()
        if guid is None:
            messagebox.showinfo(TITLE, "Open the character that should own the world first (File > Open).",
                                parent=self)
            return None
        if w.dirty:
            messagebox.showinfo(TITLE, "This world has unsaved edits. Save or discard them first: the copy is "
                                "made from the file on disk.", parent=self)
            return None
        if w.changed_on_disk():
            messagebox.showinfo(TITLE, "The world file changed on disk since it was opened. Reopen it (World "
                                "row > Revert) before making a copy.", parent=self)
            return None
        others = self._other_worlds()
        suggestions = dw_owner.suggest_player_ids(others)
        account = dw_owner.find_account(guid, [w] + others)
        folder = self.ctx.world_folder if os.path.isdir(self.ctx.world_folder) else os.path.dirname(w.path)
        stem = os.path.splitext(os.path.basename(w.path))[0]
        if file_name is None:
            file_name = self._free_name(folder, stem + " (local)")
        if world_name is None:
            world_name = "%s (local)" % (w.world_name() or stem)
        if player_id is None:
            if not confirm:
                return None
            chars = [c for c in dw_owner.ownership_summary(w)["characters"] if c["guid"] != guid]
            got = _LocalCopyDialog(self, cname, guid, suggestions, chars, file_name, world_name).result
            if got is None:
                return None
            player_id, previous_owner, file_name, world_name, clear_password = got
        try:
            file_name = dw_owner.check_slot_name(file_name)
        except ValueError as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        dest = os.path.join(folder, file_name + ".sav")
        try:
            issues = dw_owner.difficulty_info(w)["issues"]
        except (ValueError, LookupError):
            issues = ["the difficulty fields could not be read"]
        damage = ""
        if issues:
            damage = ("\n\nWARNING: this world's difficulty fields look damaged, possibly by another tool's "
                      "Standard/Custom switch, which is reported to break chest and totem ownership:\n- %s\n"
                      "The copy keeps them as they are, so owner-bound features may still not work in it."
                      % "\n- ".join(issues))
        if confirm and not messagebox.askyesno(
                TITLE, "Write a NEW world file\n%s\n\nowned by player ID %r and character %s (%s)%s?\n\n"
                "EXPERIMENTAL and untested in game. It was designed without a real dedicated-server world "
                "to compare against. The original world is not changed. The new world gets a new world "
                "GUID, so both can sit side by side. If chests or beds don't work for you in the copy, "
                "delete it and keep using the original.%s\n\nClose the game first. If the copy doesn't "
                "show up correctly, a stale Saved\\SpudCache may be hiding it: saving a world edit offers to "
                "move the cache into the editor's backups folder (it is never deleted)."
                % (dest, player_id, cname, guid,
                   ", taking over the objects of %s" % previous_owner if previous_owner else "", damage),
                icon="warning", default=messagebox.NO, parent=self):
            return None
        force = False
        if dw_save.game_is_running():
            if not messagebox.askyesno(TITLE, "Dragonwilds appears to be running. Write the copy anyway?",
                                       icon="warning", default=messagebox.NO, parent=self):
                return None
            force = True
        try:
            rep = dw_owner.make_local_copy(w.path, dest, player_id, guid, cname,
                                           previous_owner=previous_owner or None, account=account,
                                           world_name=world_name, clear_password=clear_password, force=force,
                                           allow_unsupported=bool(self.ctx.world_problems))
        except Exception as e:
            messagebox.showerror(TITLE, "No copy was written.\n\n%s" % e, parent=self)
            return None
        self.ctx.status("Local world copy written: %s" % rep["path"])
        self.ctx.refresh_world("created")
        if confirm:
            msg = "Written: %s\n\nChanged:\n- %s" % (rep["path"], "\n- ".join(rep["changes"]))
            if rep["skipped"]:
                msg += "\n\nSkipped:\n- " + "\n- ".join(rep["skipped"])
            msg += "\n\n" + "\n".join(rep["notes"])
            messagebox.showinfo(TITLE, msg, parent=self)
        return rep

    # ---- edits (in memory) --------------------------------------------------------------
    def remove_boss(self, name=None, confirm=True):
        if self.world is None:
            return None
        if name is None:
            sel = self.boss_list.curselection()
            bosses = self.world.defeated_bosses()
            if not sel or sel[0] >= len(bosses):
                messagebox.showinfo(TITLE, "Select a boss in the list first.", parent=self)
                return None
            name = bosses[sel[0]]
        if confirm and not messagebox.askyesno(
                TITLE, "Remove %r from DefeatedBossesInternalNames?%s" % (name, CONFIRM_TAIL),
                icon="warning", parent=self):
            return None
        try:
            changed = self.world.remove_defeated_boss(name)
        except Exception as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        if not changed:
            messagebox.showinfo(TITLE, "%s is not in the defeated-boss list." % name, parent=self)
            return False
        self.ctx.mark_world_dirty("Removed defeated boss %s" % name)
        return self.world.defeated_bosses()   # the bosses still recorded

    def set_tag(self, tag=None, value=None, confirm=True):
        if self.world is None:
            return None
        if tag is None:
            sel = self.tag_tree.selection()
            if not sel:
                messagebox.showinfo(TITLE, "Select a tag first.", parent=self)
                return None
            tag = self.tag_tree.item(sel[0], "values")[0]
        if value is None:
            cur = _tag_ints(self.world).get(tag)
            value = simpledialog.askinteger(TITLE, "New int32 value for\n%s\n(current: %s)" % (tag, cur),
                                            parent=self)
            if value is None:
                return None
        if confirm and not messagebox.askyesno(
                TITLE, "Set %s to %d?%s" % (tag, value, CONFIRM_TAIL), icon="warning", parent=self):
            return None
        try:
            old = _tag_ints(self.world).get(tag)
            self.world.set_tag_value(tag, value)
        except Exception as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        self.ctx.mark_world_dirty("%s %s -> %s" % (tag, old, value))
        return old

    # ---- writing --------------------------------------------------------------------------
    def save_world(self, confirm=True, clear_cache=None):
        """Save the focused world. clear_cache: True/False skips the SpudCache question
        (None: ask when confirm, the world is live and the cache has files, default No; without
        confirm, keep it). A world outside the game's SaveGames folder never clears it."""
        w = self.world
        if w is None or not w.dirty:
            return None
        if getattr(self.ctx, "world_read_only", False):
            messagebox.showwarning(TITLE, "This world is open read-only, so nothing was written.\n\n%s\n\n"
                                   "To save anyway, use \"Allow saving anyway...\" in the red "
                                   "banner." % "\n\n".join(self.ctx.world_problems), parent=self)
            return None
        if confirm and not messagebox.askyesno(
                TITLE, "Write these EXPERIMENTAL edits to\n%s?\n\n- %s\n\nFirst, ALL character and "
                "world saves are snapshotted to the editor's backups folder (pre-world-edit_*), and this file is backed up "
                "as .pyedit.bak. The result is re-read and verified before it replaces the file."
                % (w.path, "\n- ".join(self.ctx.world_changes())), icon="warning", parent=self):
            return None
        force = False
        if dw_save.game_is_running():
            if not messagebox.askyesno(
                    TITLE, "Dragonwilds appears to be running and will likely overwrite the world "
                    "when it saves.\n\nWrite anyway?", icon="warning", default=messagebox.NO,
                    parent=self):
                return None
            force = True
        # Only a live world (in the game's SaveGames) may touch the game's SpudCache.
        live = getattr(self.ctx, "world_is_live", False)
        cache = spud_cache_files(self.spud_dir) if live else []
        if clear_cache is None:
            clear_cache = bool(cache) and confirm and not force and messagebox.askyesno(
                TITLE, spud_cache_question(cache), icon="question", default=messagebox.NO, parent=self)
        try:   # reloads ctx.world; listeners redraw
            result = self.ctx.write_world(force=force, clear_spud_cache=bool(clear_cache) and live,
                                          spud_cache_dir=self.spud_dir)
        except Exception as e:
            messagebox.showerror(TITLE, "Saving the world failed; the file was not replaced.\n\n%s" % e,
                                 parent=self)
            return None
        msg = "World saved.\n\nBackup: %s" % os.path.basename(result["backup"])
        if result.get("snapshot"):
            msg += "\nFull snapshot: %s" % result["snapshot"]
        if result.get("spud_cache"):
            msg += "\n" + dw_spud.spud_cache_summary(result["spud_cache"])
        self.ctx.status(msg.replace("\n\n", " | ").replace("\n", " | "))
        if confirm:
            messagebox.showinfo(TITLE, msg, parent=self)
        return result
