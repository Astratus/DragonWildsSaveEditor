"""Characters dialog (toolbar Character row > "Characters...", or File > Manage characters...).

Lists every character save in the game's SaveCharacters folder (name, file, last modified,
in-game playtime, total level, save version) and duplicates, renames, deletes, exports and
imports them through dragonwilds_save_editor.characters, which refuses while the game runs,
snapshots all saves first and verifies every write (see that module's docstring).

Version guard: like the app's Save, a write of a save whose Version (or installed game) the editor
doesn't support is refused unless the user chooses "Allow saving anyway". As with the app's red
banner, that acknowledges exactly the problems shown (ctx.acknowledged_problems, this session only);
a file with a different problem asks again.

The open character (ctx.save) is protected: renaming, deleting or replacing it is refused while
it has unsaved changes; afterwards the editor reopens it under its new name, or closes it.

run_characters_dialog(parent, ctx, open_fn=None, folder=None) shows the dialog (modal).
"""

import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .. import characters as dw_chars

TITLE = "Characters"
INTRO = ("Every change below first checks that the game is closed and copies ALL your character "
         "and world saves to the editor's backups folder. Deleting moves the save there; nothing "
         "is ever permanently deleted.")


ASK = object()    # duplicate_selected/rename_selected: ask the user for the name
KEEP = object()   # _ask_name: the user kept the existing name unchanged


def documents_dir():
    """The user's Documents folder (the export dialog starts there), else the home folder."""
    home = os.path.expanduser("~")
    docs = os.path.join(home, "Documents")
    return docs if os.path.isdir(docs) else home


def _same(a, b):
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class CharactersDialog(tk.Toplevel):
    COLUMNS = ("name", "file", "modified", "playtime", "level", "version")
    HEADINGS = ("Name", "File", "Last modified", "Playtime", "Total level", "Version")
    WIDTHS = (130, 200, 140, 80, 80, 70)

    def __init__(self, parent, ctx, open_fn=None, folder=None):
        super().__init__(parent)
        self.title(TITLE)
        self.transient(parent)
        self.minsize(720, 360)
        self.ctx = ctx
        self.open_fn = open_fn
        self.folder = folder or dw_chars.characters_dir()
        self._rows = {}   # iid -> CharacterInfo

        body = ttk.Frame(self, padding=10)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=INTRO, wraplength=700, justify="left", foreground="#1a4d8f").pack(fill="x")
        self.folder_var = tk.StringVar(value="Folder: %s" % self.folder)
        ttk.Label(body, textvariable=self.folder_var, foreground="#555555").pack(fill="x", pady=(4, 4))

        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(0, 4))
        self.btn_open = ttk.Button(bar, text="Open", command=self.open_selected)
        self.btn_dup = ttk.Button(bar, text="Duplicate...", command=self.duplicate_selected)
        self.btn_rename = ttk.Button(bar, text="Rename...", command=self.rename_selected)
        self.btn_delete = ttk.Button(bar, text="Delete...", command=self.delete_selected)
        self.btn_export = ttk.Button(bar, text="Export...", command=self.export_selected)
        self.btn_import = ttk.Button(bar, text="Import...", command=self.import_file)
        self.btn_refresh = ttk.Button(bar, text="Refresh", command=self.refresh)
        for b in (self.btn_open, self.btn_dup, self.btn_rename, self.btn_delete, self.btn_export,
                  self.btn_import, self.btn_refresh):
            b.pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="Close", command=self.destroy).pack(side="right")

        tf = ttk.Frame(body)
        tf.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tf, columns=self.COLUMNS, show="headings", selectmode="browse", height=10)
        for col, head, w in zip(self.COLUMNS, self.HEADINGS, self.WIDTHS):
            self.tree.heading(col, text=head)
            self.tree.column(col, width=w, anchor="e" if col in ("playtime", "level", "version") else "w",
                             stretch=(col == "file"))
        ys = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=ys.set)
        self.tree.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        self.tree.tag_configure("open", font=("Segoe UI", 9, "bold"))
        self.tree.tag_configure("bad", foreground="#b00020")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())
        self.tree.bind("<Double-1>", lambda e: self.open_selected())
        self.note_var = tk.StringVar(value="")
        ttk.Label(body, textvariable=self.note_var, foreground="gray30").pack(fill="x", pady=(4, 0))
        self.refresh()

    # ---- data ---------------------------------------------------------------
    def refresh(self, select=None):
        self.tree.delete(*self.tree.get_children())
        self._rows.clear()
        rows = dw_chars.list_characters(self.folder, self.ctx.game)
        for i, info in enumerate(rows):
            iid = "c%d" % i
            self._rows[iid] = info
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(info.modified))
            tags = []
            if _same(info.path, self.ctx.path):
                tags.append("open")
            if info.error:
                tags.append("bad")
                values = ("(unreadable)", info.file, when, "", "", "")
            else:
                name = info.name or "?"
                if info.hardcore:
                    name += " (hardcore)"
                values = (name, info.file, when, dw_chars.format_playtime(info.playtime),
                          info.total_level, info.version)
            self.tree.insert("", "end", iid=iid, values=values, tags=tags)
            if select and _same(info.path, select):
                self.tree.selection_set(iid)
                self.tree.see(iid)
        if not rows:
            self.note_var.set("No character saves found in this folder." if os.path.isdir(self.folder)
                              else "The game's character folder does not exist yet.")
        else:
            self.note_var.set("%d character save(s). Bold: the one open in the editor." % len(rows))
        self._update_buttons()

    def selected(self):
        sel = self.tree.selection()
        return self._rows.get(sel[0]) if sel else None

    def select_path(self, path):
        for iid, info in self._rows.items():
            if _same(info.path, path):
                self.tree.selection_set(iid)
                self._update_buttons()
                return True
        return False

    def _update_buttons(self):
        info = self.selected()
        ok = info is not None and not info.error
        for b, on in ((self.btn_open, ok and self.open_fn is not None), (self.btn_dup, ok),
                      (self.btn_rename, ok), (self.btn_delete, info is not None), (self.btn_export, ok)):
            b.state(["!disabled"] if on else ["disabled"])

    # ---- helpers --------------------------------------------------------------
    def _is_open(self, path):
        return _same(path, self.ctx.path)

    def _refuse_if_dirty(self, path, action):
        if self._is_open(path) and self.ctx.dirty:
            messagebox.showwarning(TITLE, "%s is open in the editor with unsaved changes. Save or "
                                   "revert them first, then %s it." % (os.path.basename(path), action),
                                   parent=self)
            return True
        return False

    def _run(self, what, fn, *args, version_checked=True, **kw):
        """Call fn. On GameRunningError ask to retry with force=True. On UnsupportedVersionError,
        retry with allow_unsupported=True if the user already acknowledged every one of its
        problems this session (ctx.acknowledged_problems, the app's per-problem "Allow saving
        anyway"); otherwise ask, and on Yes acknowledge exactly those problems. Other errors are
        shown. Returns fn's result, or None if it failed or was cancelled."""
        acked = getattr(self.ctx, "acknowledged_problems", None)
        if acked is None:
            acked = self.ctx.acknowledged_problems = set()
        while True:
            try:
                return fn(*args, **kw)
            except dw_chars.GameRunningError as e:
                if not messagebox.askyesno(
                        TITLE, "%s\n\nThe game may overwrite or ignore the change. %s anyway?" % (e, what),
                        icon="warning", default="no", parent=self):
                    self.ctx.status("%s cancelled: the game is running." % what)
                    return None
                kw["force"] = True
            except dw_chars.UnsupportedVersionError as e:
                problems = list(getattr(e, "problems", None) or [str(e)])
                if not version_checked:
                    messagebox.showerror(TITLE, "%s failed:\n\n%s" % (what, e), parent=self)
                    return None
                if not all(p in acked for p in problems):
                    if not messagebox.askyesno(
                            TITLE, "Allow saving anyway, for this session only?\n\n- %s\n\nThe editor may "
                            "not understand this file correctly, and saving could damage it. A backup is "
                            "still made before every write; keep your own backup of the Saved folder too."
                            % "\n- ".join(problems), icon="warning", default="no", parent=self):
                        self.ctx.status("%s cancelled: unsupported save version." % what)
                        return None
                    acked.update(problems)
                    self.ctx.status("Saving allowed for this session despite the version warning.")
                    if hasattr(self.ctx, "refresh_world"):
                        self.ctx.refresh_world("readonly")   # banner, world Save button, World tab
                kw["allow_unsupported"] = True
            except dw_chars.CharacterExistsError:
                raise
            except (OSError, ValueError, RuntimeError, LookupError) as e:
                messagebox.showerror(TITLE, "%s failed:\n\n%s" % (what, e), parent=self)
                return None

    def _ask_name(self, title, prompt, initial="", keep=None):
        """Ask for a character name until it is valid or the user cancels (None). If keep is
        given and the user leaves exactly that name, return KEEP (it need not pass the strict rule)."""
        value = initial
        while True:
            value = simpledialog.askstring(title, prompt, initialvalue=value, parent=self)
            if value is None:
                return None
            if keep is not None and value.strip() == keep:
                return KEEP
            try:
                return dw_chars.validate_name(value)
            except ValueError as e:
                messagebox.showerror(title, str(e), parent=self)

    # ---- actions ----------------------------------------------------------------
    def open_selected(self):
        info = self.selected()
        if info is None or info.error or self.open_fn is None:
            return None
        self.open_fn(info.path)
        self.refresh(select=info.path)
        return info.path

    def duplicate_selected(self, new_name=ASK):
        """new_name: ASK (prompt), None (keep the name, next #N) or a new name."""
        info = self.selected()
        if info is None or info.error:
            return None
        if new_name is ASK:
            unsaved = ("\n\nThe copy is made from the file on disk: unsaved edits in the editor are "
                       "NOT included." if self._is_open(info.path) and self.ctx.dirty else "")
            answer = self._ask_name(
                "Duplicate character",
                "Name for the copy of %s (keep it to number the copy #2, #3...; a new name uses "
                "letters, digits, spaces, - and _, up to %d characters).\n\n"
                "The copy gets a NEW character identity (GUID), so worlds treat it as a new "
                "player: it may not own what the original built.%s"
                % (info.name, dw_chars.NAME_MAX_LEN, unsaved), initial=info.name or "", keep=info.name)
            if answer is None:
                return None
            new_name = None if answer is KEEP else answer
        if info.hardcore and not messagebox.askyesno(
                TITLE, "%s is a HARDCORE character. The copy keeps its associated world "
                "(Hardcore.AssociatedWorld), but that world won't know the copy's new GUID, so how the "
                "game treats the copy there is unknown.\n\nDuplicate it anyway?" % info.name,
                icon="warning", default="no", parent=self):
            return None
        path = self._run("Duplicate", dw_chars.duplicate_character, info.path, new_name=new_name)
        if path:
            self.ctx.status("Duplicated %s to %s" % (info.file, os.path.basename(path)))
            self.refresh(select=path)
        return path

    @staticmethod
    def _valid(name):
        try:
            dw_chars.validate_name(name)
            return True
        except ValueError:
            return False

    def rename_selected(self, new_name=ASK):
        info = self.selected()
        if info is None or info.error or self._refuse_if_dirty(info.path, "rename"):
            return None
        if new_name is ASK:
            new_name = self._ask_name(
                "Rename character",
                "New name for %s (letters, digits, spaces, - and _; up to %d characters).\n\n"
                "The name inside the save and the file name both change; the character's "
                "identity (GUID) stays the same." % (info.name, dw_chars.NAME_MAX_LEN),
                initial=info.name if self._valid(info.name) else "")
            if new_name is None:
                return None
        was_open = self._is_open(info.path)
        path = self._run("Rename", dw_chars.rename_character, info.path, new_name)
        if path:
            if was_open:
                self.ctx.load(path)
            self.ctx.status("Renamed %s to %s (%s)" % (info.name, new_name, os.path.basename(path)))
            self.refresh(select=path)
        return path

    def delete_selected(self):
        info = self.selected()
        if info is None or self._refuse_if_dirty(info.path, "delete"):
            return None
        label = info.name or info.file
        if not messagebox.askyesno(
                "Delete character",
                "Delete %s?\n\nFile: %s\n\nThe save (and its backup files) is MOVED to the editor's "
                "backups folder (deleted-character_<date>), not destroyed: copy it back into the "
                "SaveCharacters folder to restore it." % (label, info.file),
                icon="warning", default="no", parent=self):
            return None
        was_open = self._is_open(info.path)
        dest = self._run("Delete", dw_chars.delete_character, info.path, version_checked=False)
        if dest:
            if was_open:
                self.ctx.close()
            self.ctx.status("Moved %s to %s" % (info.file, dest))
            messagebox.showinfo(TITLE, "%s was moved to:\n%s" % (info.file, dest), parent=self)
            self.refresh()
        return dest

    def export_selected(self, dest=None):
        info = self.selected()
        if info is None or info.error:
            return None
        if dest is None:
            dest = filedialog.asksaveasfilename(
                parent=self, title="Export character", initialdir=documents_dir(), initialfile=info.file,
                defaultextension=".json",
                filetypes=[("Character saves", "*.json"), ("All files", "*.*")])
            if not dest:
                return None
        # The save dialog already asked before overwriting an existing file.
        out = self._run("Export", dw_chars.export_character, info.path, dest, overwrite=True,
                        version_checked=False)
        if out:
            self.ctx.status("Exported %s to %s" % (info.file, out))
            messagebox.showinfo(TITLE, "Exported to:\n%s" % out, parent=self)
        return out

    def import_file(self, src=None):
        if src is None:
            src = filedialog.askopenfilename(
                parent=self, title="Import character", filetypes=[("Character saves", "*.json"),
                                                                   ("All files", "*.*")])
            if not src:
                return None
        try:
            s, existing = dw_chars.check_import(src, self.folder)
        except (OSError, ValueError) as e:
            messagebox.showerror(TITLE, "Cannot import %s:\n\n%s" % (os.path.basename(src), e), parent=self)
            return None
        name = s.root["meta_data"].get("char_name")
        new_name = None
        try:
            dw_chars.file_stem(name)
        except ValueError:
            new_name = self._ask_name("Import character", "The imported character's name %r can't be used "
                                      "in a file name. Give it a new name:" % (name,))
            if new_name is None:
                return None
        replace = as_copy = False
        if existing:
            ans = messagebox.askyesnocancel(
                "Import character",
                "%s is the SAME character (same identity) as the existing save %s.\n\n"
                "Yes: replace the existing save (it is backed up first).\n"
                "No: import it as a separate copy with a new identity.\n"
                "Cancel: do nothing." % (os.path.basename(src), os.path.basename(existing)),
                icon="warning", default="cancel", parent=self)
            if ans is None:
                return None
            if ans:
                if self._refuse_if_dirty(existing, "replace"):
                    return None
                replace = True
            else:
                note = dw_chars.hardcore_note(s.root)
                if note and not messagebox.askyesno(TITLE, note + "\n\nImport it as a copy anyway?",
                                                    icon="warning", default="no", parent=self):
                    return None
                as_copy = True
        was_open = bool(existing) and replace and self._is_open(existing)
        try:
            r = self._run("Import", dw_chars.import_character, src, self.folder, new_name=new_name,
                          replace=replace, as_copy=as_copy)
        except dw_chars.CharacterExistsError as e:   # appeared since check_import
            messagebox.showerror(TITLE, "Import failed:\n\n%s" % e, parent=self)
            return None
        if r is None:
            return None
        if was_open:
            self.ctx.load(r.path)   # the replaced character is now this file (maybe under a new name)
        msg = "Imported to %s." % os.path.basename(r.path)
        if r.backup:
            msg += "\nThe previous version is kept as %s." % os.path.basename(r.backup)
        if r.retired:
            msg += "\nThe replaced save %s was moved to %s." % (os.path.basename(r.replaced), r.retired)
        if r.new_guid:
            msg += "\nIt was given a new identity (GUID)."
        self.ctx.status(msg.replace("\n", " "))
        messagebox.showinfo(TITLE, msg, parent=self)
        self.refresh(select=r.path)
        return r


def run_characters_dialog(parent, ctx, open_fn=None, folder=None):
    dlg = CharactersDialog(parent, ctx, open_fn=open_fn, folder=folder)
    try:
        dlg.grab_set()
    except tk.TclError:
        pass
    parent.wait_window(dlg)
    return dlg
