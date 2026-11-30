"""Side Quests tab: revert-only checkpoints for the few side quests whose state is fully
understood (data/side_quests.json, engine sidequests.py).

Works like the Main Quest tab: one confirmation, a second one for "high" checkpoints, and
saving through the app first snapshots ALL character + world saves (ctx.needs_full_snapshot).
A revert touches only that side quest's own record and map markers.
"""

import tkinter as tk
from tkinter import messagebox, ttk

from .. import questline as L
from .. import sidequests as SQ

STATUS_TEXT = {"current": "You are here", "available": "Can revert here", "ahead": "Ahead",
               "disabled": "Not available"}


class SideQuestsTab(ttk.Frame):
    def __init__(self, master, ctx):
        super().__init__(master)
        self.ctx = ctx
        try:
            self.data = SQ.load(main=L.load())
            self.load_error = None
        except Exception as e:  # missing/broken data file, or a side quest overlapping the main line
            self.data = {"quests": []}
            self.load_error = str(e)
        self._build()
        ctx.on_change(self.refresh)
        self.refresh()

    def _build(self):
        ttk.Label(
            self, foreground="#8a4b00", wraplength=1000, justify="left",
            text=("Only a few side quests are listed: ones whose whole state is in their own quest record, with "
                  "no switches, doors or world events, and that no other quest depends on. You can only move a "
                  "side quest BACK, for example to replay it. Nothing else changes: the main quest, other side "
                  "quests, items, rewards and recipes stay as they are. Saving first copies ALL your character "
                  "and world saves to the backups folder.")
        ).pack(fill="x", padx=8, pady=(8, 4))

        self.pos_var = tk.StringVar()
        ttk.Label(self, textvariable=self.pos_var, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=8)

        self.tree = ttk.Treeview(self, columns=("conf", "status"), show="tree headings",
                                 height=8, selectmode="browse")
        self.tree.heading("#0", text="Side quest / checkpoint")
        self.tree.heading("conf", text="Confidence")
        self.tree.heading("status", text="Status")
        self.tree.column("#0", width=520)
        self.tree.column("conf", width=90, anchor="center")
        self.tree.column("status", width=130, anchor="center")
        self.tree.tag_configure("current", background="#dff0d8")
        self.tree.tag_configure("available", foreground="#1a4f8a")
        self.tree.tag_configure("ahead", foreground="#777777")
        self.tree.tag_configure("disabled", foreground="#aaaaaa")
        self.tree.pack(fill="x", padx=8, pady=4)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show())

        row = ttk.Frame(self)
        row.pack(fill="x", padx=8)
        self.apply_btn = ttk.Button(row, text="Revert to this checkpoint", command=self.apply_selected)
        self.apply_btn.pack(side="left")

        self.detail = tk.Text(self, height=16, wrap="word", state="disabled")
        self.detail.pack(fill="both", expand=True, padx=8, pady=(4, 8))

    def _set_detail(self, text):
        self.detail.config(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.config(state="disabled")

    def _selected(self):
        """(quest, checkpoint) for a selected checkpoint row, (quest, None) for a quest row."""
        sel = self.tree.selection()
        if not sel:
            return None, None
        try:
            return SQ.checkpoint(self.data, sel[0])
        except KeyError:
            try:
                return SQ.quest(self.data, sel[0]), None
            except KeyError:
                return None, None

    def refresh(self):
        keep = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        if self.load_error:
            self.pos_var.set("Side-quest data could not be loaded: %s" % self.load_error)
            self._set_detail("")
            self.apply_btn.state(["disabled"])
            return
        if not self.ctx.save:
            self.pos_var.set("Open a save file to manage side quests.")
            self._set_detail("")
            self.apply_btn.state(["disabled"])
            return
        self.pos_var.set("%d side quest(s) can be reverted. Select a checkpoint." % len(self.data["quests"]))
        for q in self.data["quests"]:
            self.tree.insert("", "end", iid=q["quest_id"], open=True,
                             text="%s (%s): %s" % (q["name"], q.get("region", "?"),
                                                    SQ.position_text(self.ctx.save, q)),
                             values=("", ""))
            for cp in q["checkpoints"]:
                st, _ = SQ.status(self.ctx.save, self.data, q, cp)
                conf = cp.get("confidence", "")
                if SQ.needs_ack(cp) and cp.get("enabled"):
                    conf += " (!)"
                self.tree.insert(q["quest_id"], "end", iid=cp["id"], text=cp["label"], tags=(st,),
                                 values=(conf, STATUS_TEXT[st]))
        if keep and self.tree.exists(keep[0]):
            self.tree.selection_set(keep[0])
            self.tree.see(keep[0])
        self._show()

    def _show(self):
        q, cp = self._selected()
        if not q or not self.ctx.save:
            self._set_detail("")
            self.apply_btn.state(["disabled"])
            return
        if cp is None:
            lines = [q["name"], "Region: %s" % q.get("region", "?"),
                     "Current position: %s" % SQ.position_text(self.ctx.save, q), ""]
            if q.get("wiki_summary"):
                lines += [q["wiki_summary"], ""]
            if q.get("wiki"):
                lines.append("Wiki: %s" % q["wiki"])
            self._set_detail("\n".join(lines))
            self.apply_btn.state(["disabled"])
            return
        st, why = SQ.status(self.ctx.save, self.data, q, cp)
        lines = [cp["label"], "Status: %s. %s" % (STATUS_TEXT[st], why), ""]
        if SQ.needs_ack(cp):
            lines += ["CONFIDENCE: %s (not very high). The inference that held it back:" % cp.get("confidence"),
                      "  " + SQ.inference_text(cp), ""]
        if st == "available":
            plan = SQ.plan(self.ctx.save, q, cp)
            lines.append("Reverting here would change:")
            lines += ["  " + p for p in plan] or ["  (nothing)"]
            lines.append("")
        if cp.get("open_questions"):
            lines += ["Good to know:"] + ["  - " + x for x in cp["open_questions"]] + [""]
        if cp.get("evidence"):
            lines += ["Evidence:"] + ["  - %s" % e for e in cp["evidence"][:12]]
        self._set_detail("\n".join(lines))
        self.apply_btn.state(["!disabled"] if st == "available" else ["disabled"])

    def apply_selected(self):
        q, cp = self._selected()
        if not cp or not self.ctx.save:
            return False
        try:
            plan = SQ.plan(self.ctx.save, q, cp)
        except Exception as e:
            messagebox.showerror("Side quest", str(e), parent=self)
            return False
        shown = "\n".join(plan[:40]) + ("\n..." if len(plan) > 40 else "")
        text = ("Revert the side quest %s to:\n%s\n\n%s\n\nOnly this quest's record and map marker change. "
                "Nothing is written until you Save. Saving first snapshots all character and world saves."
                % (q["name"], cp["label"], shown or "(no changes)"))
        if not messagebox.askyesno("Revert side quest", text, icon="warning", parent=self):
            return False
        ack = False
        if SQ.needs_ack(cp):
            warn = ("This checkpoint is rated %s confidence, NOT very high.\n\nWhat held it back:\n%s\n\n"
                    "Every quest value was traced to the game's quest scripts except the point above. Your saves "
                    "will still be snapshotted before writing.\n\nAre you sure you want to revert to it?"
                    % (cp.get("confidence"), SQ.inference_text(cp)))
            if not messagebox.askyesno("Confirm %s-confidence checkpoint" % cp.get("confidence"), warn,
                                       icon="warning", default="no", parent=self):
                return False
            ack = True
        try:
            SQ.apply(self.ctx.save, self.data, q, cp, acknowledged=ack)
        except Exception as e:
            messagebox.showerror("Side quest", "Could not revert:\n\n%s" % e, parent=self)
            return False
        self.ctx.needs_full_snapshot = True
        self.ctx.mark_dirty("Side quest reverted: %s" % cp["label"])
        return True
