"""World tab > Settings (EXPERIMENTAL): view and edit the focused world's settings.

Name, password (masked, with a reveal toggle), crossplay, the in-game clock, the difficulty
mode (read-only) and the custom difficulty values (editable only in an already-Custom world).
All edits go through dragonwilds_save_editor.world_settings on ctx.world IN MEMORY and are
written by the World row's Save (ctx.write_world()). Editing needs the app-wide
ctx.experimental_enabled flag (Options > Enable experimental world edits). The password is
never put in a status message, change note or log.
"""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .. import world_settings as dw_ws

TITLE = "World settings (experimental)"
NOTE = ("EXPERIMENTAL and untested in game. Values are read from the world's header table "
        "(INFO/CINF) and from WorldSaveSettings; where a setting has both copies, both are "
        "edited, because it is unknown which copy the game reads. The game's own .sav.backup "
        "copy is not updated, so it keeps the old name and password. Edits stay in memory until "
        "you save the world in the World row.")
GATE_NOTE = "Read-only: turn on Options > Enable experimental world edits to edit these settings."
STANDARD_NOTE = ("Custom difficulty values are shown read-only: switching between Standard and "
                 "Custom is not supported (it is reported to break ownership of chests and totems).")


def _experimental_on(ctx):
    flag = getattr(ctx, "experimental_enabled", None)
    try:
        return bool(flag.get()) if flag is not None else False
    except Exception:
        return False


class WorldSettingsPanel(ttk.Frame):
    def __init__(self, master, ctx):
        super().__init__(master, padding=6)
        self.ctx = ctx
        self.name_var = tk.StringVar()
        self.pw_var = tk.StringVar()
        self.reveal_var = tk.BooleanVar(value=False)
        self.cross_var = tk.BooleanVar(value=False)
        self.hour_var = tk.StringVar()
        self.minute_var = tk.StringVar()
        self.day_var = tk.StringVar()
        self.mode_var = tk.StringVar()
        self.gate_var = tk.StringVar()
        self.custom_note = tk.StringVar()
        self._loaded = {}
        self._custom = []
        self._shown_world = None   # the WorldFile whose values the form was last filled from
        self._reset_form = True    # next _fill overwrites the form (set after our own edits)
        self._build()
        ctx.on_world_change(self._fill)
        flag = getattr(ctx, "experimental_enabled", None)
        if hasattr(flag, "trace_add"):
            flag.trace_add("write", lambda *a: self._update_buttons())
        self._fill()

    # ---- layout -----------------------------------------------------------------------
    def _build(self):
        ttk.Label(self, text=NOTE, wraplength=980, justify="left").pack(fill="x")
        ttk.Label(self, textvariable=self.gate_var, foreground="#8a1c1c").pack(fill="x", pady=(2, 4))
        form = ttk.Frame(self)
        form.pack(fill="x")
        r = 0
        ttk.Label(form, text="World name:").grid(row=r, column=0, sticky="w", pady=2)
        self.e_name = ttk.Entry(form, textvariable=self.name_var, width=40)
        self.e_name.grid(row=r, column=1, columnspan=4, sticky="w")
        r += 1
        ttk.Label(form, text="Password:").grid(row=r, column=0, sticky="w", pady=2)
        self.e_pw = ttk.Entry(form, textvariable=self.pw_var, width=40, show="*")
        self.e_pw.grid(row=r, column=1, columnspan=4, sticky="w")
        ttk.Checkbutton(form, text="Reveal", variable=self.reveal_var,
                        command=self._apply_reveal).grid(row=r, column=5, sticky="w", padx=6)
        r += 1
        self.c_cross = ttk.Checkbutton(form, text="Crossplay enabled", variable=self.cross_var)
        self.c_cross.grid(row=r, column=1, columnspan=4, sticky="w", pady=2)
        r += 1
        ttk.Label(form, text="Time of day:").grid(row=r, column=0, sticky="w", pady=2)
        self.s_hour = ttk.Spinbox(form, from_=0, to=23, width=4, textvariable=self.hour_var, format="%02.0f")
        self.s_hour.grid(row=r, column=1, sticky="w")
        ttk.Label(form, text=":").grid(row=r, column=2)
        self.s_min = ttk.Spinbox(form, from_=0, to=59, width=4, textvariable=self.minute_var, format="%02.0f")
        self.s_min.grid(row=r, column=3, sticky="w")
        ttk.Label(form, textvariable=self.day_var).grid(row=r, column=4, columnspan=2, sticky="w", padx=6)
        r += 1
        ttk.Label(form, text="Difficulty mode:").grid(row=r, column=0, sticky="w", pady=2)
        ttk.Label(form, textvariable=self.mode_var).grid(row=r, column=1, columnspan=5, sticky="w")
        r += 1
        self.btn_apply = ttk.Button(form, text="Apply changes (experimental)...", command=self.apply)
        self.btn_apply.grid(row=r, column=1, columnspan=4, sticky="w", pady=(6, 2))

        ttk.Label(self, text="Custom difficulty settings:").pack(anchor="w", pady=(10, 0))
        ttk.Label(self, textvariable=self.custom_note, wraplength=980, justify="left").pack(fill="x")
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        cols = ("setting", "value", "type", "copies")
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=10, selectmode="browse")
        for c, h, w in zip(cols, ("Setting", "Value", "Stored as", "Copies"), (360, 120, 100, 300)):
            tree.heading(c, text=h)
            tree.column(c, width=w, anchor="w", stretch=(c == "copies"))
        ys = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=ys.set)
        tree.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())
        self.custom_tree = tree
        b = ttk.Frame(self)
        b.pack(fill="x", pady=(6, 0))
        self.btn_custom = ttk.Button(b, text="Set value of selected (experimental)...", command=self.set_custom)
        self.btn_custom.pack(side="left")

    def _apply_reveal(self):
        self.e_pw.configure(show="" if self.reveal_var.get() else "*")

    # ---- display ----------------------------------------------------------------------------
    @property
    def settings(self):
        return dw_ws.WorldSettings(self.ctx.world) if self.ctx.world is not None else None

    def _clear_form(self):
        for v in (self.name_var, self.pw_var, self.hour_var, self.minute_var, self.day_var, self.mode_var):
            v.set("")
        self.cross_var.set(False)

    def _fill(self):
        s = self.settings
        # Overwrite the form only for a different world, a load/reload/save/restore, or after
        # this panel's own edit; another tab's edit, "allow saving anyway" or a new file written
        # elsewhere (a local copy) keeps whatever is half typed here.
        kept = getattr(self.ctx, "world_view_kept", None)
        kept = kept() if kept is not None else getattr(self.ctx, "world_event", None) == "edit"
        reset = self._reset_form or self.ctx.world is not self._shown_world or not kept
        self._reset_form = False
        self._shown_world = self.ctx.world
        self.custom_tree.delete(*self.custom_tree.get_children())
        self._custom = []
        if s is None:
            self._loaded = {}
            self._clear_form()
            self.custom_note.set("No world loaded.")
            self._update_buttons()
            return
        try:
            clock = s.clock()
            loaded = {"name": s.name(), "password": s.password(), "crossplay": s.crossplay(), "clock": clock}
            code, _label = s.mode()
            custom = s.custom_settings()
            reason = s.custom_read_only_reason()
        except Exception as e:   # undecodable settings must fail soft
            self._loaded = {}
            self._clear_form()
            self.custom_note.set("Could not decode the world settings: %s" % e)
            self._update_buttons()
            return
        if reset or loaded != self._loaded:
            self.name_var.set(loaded["name"] or "")
            self.pw_var.set(loaded["password"] or "")
            self.cross_var.set(bool(loaded["crossplay"]))
            if clock is not None:
                self.hour_var.set("%02d" % clock[1])
                self.minute_var.set("%02d" % clock[2])
            else:
                self.hour_var.set("")
                self.minute_var.set("")
        self._loaded = loaded
        if clock is not None:
            self.day_var.set("on in-game day %d (forward only; the day is kept)" % clock[0])
        else:
            self.day_var.set("(no in-game clock found)")
        mode = dw_ws.mode_display(code)
        if not s.mode_consistent():
            mode += " - WARNING: the header and WorldSaveSettings disagree %s" % (s.mode_copies(),)
        self.mode_var.set(mode + ". Read-only; hardcore state %s." % s.hardcore_state())
        for i, c in enumerate(custom):
            value = "?" if c.value is None else ("%g" % c.value if isinstance(c.value, float) else str(c.value))
            copies = " + ".join(c.copies)
            if len(c.copies) == 2 and not c.consistent:
                copies += " (DIFFERENT values)"
            self.custom_tree.insert("", "end", iid="s%d" % i, values=(c.tag, value, c.kind_label, copies))
        self._custom = custom
        note = "%d value(s). " % len(custom) if custom else "This world stores no custom difficulty values. "
        if reason:
            note += STANDARD_NOTE
        elif any(c.kind == "unknown" for c in custom):
            note += ("Every value is 0, so their type (float or integer) is unknown; they are "
                     "read-only.")
        else:
            note += ("The value type is inferred from the stored values (marked '?'). Ranges are "
                     "unknown: only the type is checked.")
        self.custom_note.set(note)
        self._update_buttons()

    def _update_buttons(self):
        s = self.settings
        on = s is not None and _experimental_on(self.ctx) and bool(self._loaded)
        self.gate_var.set("" if s is None or _experimental_on(self.ctx) else GATE_NOTE)
        for w in (self.e_name, self.e_pw, self.c_cross, self.s_hour, self.s_min, self.btn_apply):
            w.state(["!disabled"] if on else ["disabled"])
        if on and self._loaded.get("password") is None:
            self.e_pw.state(["disabled"])
        if on and self._loaded.get("crossplay") is None:
            self.c_cross.state(["disabled"])
        if on and self._loaded.get("clock") is None:
            self.s_hour.state(["disabled"])
            self.s_min.state(["disabled"])
        sel = self.custom_tree.selection()
        picked = self._custom[int(sel[0][1:])] if sel and int(sel[0][1:]) < len(self._custom) else None
        custom_on = (on and picked is not None and s.custom_read_only_reason() is None
                     and picked.kind in ("float", "int"))
        self.btn_custom.state(["!disabled"] if custom_on else ["disabled"])

    # ---- edits (in memory) -----------------------------------------------------------------
    def _gate(self):
        if self.ctx.world is None:
            return False
        if not _experimental_on(self.ctx):
            messagebox.showinfo(TITLE, GATE_NOTE, parent=self)
            return False
        return True

    def pending_changes(self):
        """[(kind, value, description)] for form fields that differ from the world."""
        out = []
        L = self._loaded
        if not L:
            return out
        typed = self.name_var.get()
        if L.get("name") is not None and typed != L["name"] and typed.strip() != L["name"]:
            name = typed.strip()
            out.append(("name", name, "World name: %r -> %r" % (L["name"], name)))
        if L.get("password") is not None and self.pw_var.get() != L["password"]:
            out.append(("password", self.pw_var.get(),
                        "Password: removed" if not self.pw_var.get() else "Password: changed"))
        if L.get("crossplay") is not None and bool(self.cross_var.get()) != L["crossplay"]:
            out.append(("crossplay", bool(self.cross_var.get()),
                        "Crossplay: %s" % ("on" if self.cross_var.get() else "off")))
        if L.get("clock") is not None:
            try:
                hm = (int(self.hour_var.get()), int(self.minute_var.get()))
            except ValueError:
                raise dw_ws.SettingsError("the time of day must be two whole numbers (hour, minute)")
            if hm != tuple(L["clock"][1:]):
                if hm < tuple(L["clock"][1:]):
                    raise dw_ws.SettingsError("the time of day can only be moved forward (now %02d:%02d)"
                                              % tuple(L["clock"][1:]))
                out.append(("clock", hm, "Time of day: %02d:%02d -> %02d:%02d" % (L["clock"][1:] + hm)))
        return out

    def apply(self, confirm=True):
        """Apply the form's changes to ctx.world in memory. Returns the change descriptions
        (None if cancelled or refused)."""
        if not self._gate():
            return None
        s = self.settings
        try:
            changes = self.pending_changes()
            warnings = []
            # Validate everything first so a bad field changes nothing.
            for kind, value, _d in changes:
                if kind == "name":
                    warnings += dw_ws.validate_world_name(value)[1]
                elif kind == "password":
                    dw_ws.validate_password(value)
                elif kind == "clock":
                    if not (0 <= value[0] <= 23 and 0 <= value[1] <= 59):
                        raise dw_ws.SettingsError("the time must be 00:00 to 23:59")
        except (ValueError, LookupError) as e:   # SettingsError, spud.FormatError, KeyError...
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        if not changes:
            messagebox.showinfo(TITLE, "Nothing to apply: the form matches the world.", parent=self)
            return []
        if any(k == "clock" for k, _v, _d in changes):
            warnings += list(dw_ws.CLOCK_WARNINGS)
        text = ("Apply these EXPERIMENTAL world setting changes?\n\n- %s" % "\n- ".join(d for _k, _v, d in changes))
        if warnings:
            text += "\n\nNotes:\n- " + "\n- ".join(warnings)
        text += "\n\nNothing is written until you save the world."
        if confirm and not messagebox.askyesno(TITLE, text, icon="warning", default=messagebox.NO, parent=self):
            return None
        done = []
        try:
            for kind, value, desc in changes:
                if kind == "name":
                    s.set_name(value)
                elif kind == "password":
                    s.set_password(value)
                elif kind == "crossplay":
                    s.set_crossplay(value)
                elif kind == "clock":
                    s.set_clock(*value)
                done.append(desc)
        except (ValueError, LookupError) as e:
            messagebox.showerror(TITLE, "%s\n\nChanges already applied: %s"
                                 % (e, "; ".join(done) or "none"), parent=self)
        if done:
            self._reset_form = True
            self.ctx.mark_world_dirty("; ".join(done))
        return done

    def set_custom(self, tag=None, value=None, confirm=True):
        """Set one custom difficulty value (both copies). Returns the old value, or None."""
        if not self._gate():
            return None
        s = self.settings
        reason = s.custom_read_only_reason()
        if reason:
            messagebox.showinfo(TITLE, reason, parent=self)
            return None
        if tag is None:
            sel = self.custom_tree.selection()
            if not sel:
                messagebox.showinfo(TITLE, "Select a setting first.", parent=self)
                return None
            tag = self._custom[int(sel[0][1:])].tag
        cur = s.custom_setting(tag)
        if cur is None:
            messagebox.showerror(TITLE, "This world has no setting %s." % tag, parent=self)
            return None
        if cur.kind not in ("float", "int"):
            messagebox.showinfo(TITLE, "%s is read-only: its stored type is %s." % (cur.tag, cur.kind_label),
                                parent=self)
            return None
        if value is None:
            value = simpledialog.askstring(TITLE, "New value for\n%s\n(current: %s, stored as %s)"
                                           % (cur.tag, cur.value, cur.kind_label), parent=self)
            if value is None:
                return None
        try:
            _raw, new, warnings = dw_ws.validate_custom_value(cur.kind, value)
        except (ValueError, LookupError) as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        if confirm and not messagebox.askyesno(
                TITLE, "Set %s from %s to %s?\n\n- %s\n\nNothing is written until you save the world."
                % (cur.tag, cur.value, new, "\n- ".join(warnings)), icon="warning", default=messagebox.NO,
                parent=self):
            return None
        try:
            s.set_custom(cur.tag, value)
        except (ValueError, LookupError) as e:
            messagebox.showerror(TITLE, str(e), parent=self)
            return None
        self._reset_form = True
        self.ctx.mark_world_dirty("%s %s -> %s" % (cur.tag, cur.value, new))
        return cur.value
