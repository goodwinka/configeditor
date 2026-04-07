#!/usr/bin/env python3
"""
Universal JSON-like preset editor.
Parses the nested-escaped-JSON format and displays an editable tree.
Usage: python preset_editor.py [file_path]
"""

import json
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


def deep_parse(obj):
    """Recursively try to parse any string that looks like JSON."""
    if isinstance(obj, str):
        s = obj.strip()
        if s and s[0] in ('{', '[', '"'):
            try:
                parsed = json.loads(s)
                return deep_parse(parsed)
            except (json.JSONDecodeError, ValueError):
                pass
        return obj
    if isinstance(obj, dict):
        return {k: deep_parse(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [deep_parse(v) for v in obj]
    return obj


def deep_serialize(obj, original_obj):
    """
    Re-serialize obj to match the nesting/escaping structure of original_obj.
    If original_obj was a string containing JSON, we serialize obj back to a JSON string.
    """
    if isinstance(original_obj, str):
        s = original_obj.strip()
        if s and s[0] in ('{', '[', '"'):
            try:
                inner_original = json.loads(s)
                inner_serialized = deep_serialize(obj, inner_original)
                return json.dumps(inner_serialized, ensure_ascii=False)
            except (json.JSONDecodeError, ValueError):
                pass
        return obj  # plain string
    if isinstance(original_obj, dict) and isinstance(obj, dict):
        result = {}
        for k in obj:
            orig_v = original_obj.get(k, obj[k])
            result[k] = deep_serialize(obj[k], orig_v)
        return result
    if isinstance(original_obj, list) and isinstance(obj, list):
        result = []
        for i, v in enumerate(obj):
            orig_v = original_obj[i] if i < len(original_obj) else v
            result.append(deep_serialize(v, orig_v))
        return result
    return obj


class PresetEditor:
    def __init__(self, root):
        self.root = root
        self.root.title("Preset Editor")
        self.root.geometry("900x650")

        self.file_path = None
        self.raw_data = None   # original parsed Python obj (with escaped strings intact)
        self.data = None       # fully deep-parsed data
        self._outer_braces = False  # True when file uses the {"..."} wrapping format

        # --- toolbar ---
        toolbar = ttk.Frame(root)
        toolbar.pack(fill=tk.X, padx=5, pady=3)
        ttk.Button(toolbar, text="Open", command=self.open_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Save", command=self.save_file).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Save As…", command=self.save_as).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Collapse All", command=self.collapse_all).pack(side=tk.LEFT, padx=2)
        ttk.Button(toolbar, text="Expand All", command=self.expand_all).pack(side=tk.LEFT, padx=2)

        self.path_label = ttk.Label(toolbar, text="No file loaded")
        self.path_label.pack(side=tk.RIGHT, padx=5)

        # --- search ---
        search_frame = ttk.Frame(root)
        search_frame.pack(fill=tk.X, padx=5, pady=2)
        ttk.Label(search_frame, text="Search:").pack(side=tk.LEFT)
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.do_search())
        ttk.Entry(search_frame, textvariable=self.search_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)

        # --- treeview + edit area ---
        pane = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=5, pady=3)

        tree_frame = ttk.Frame(pane)
        pane.add(tree_frame, weight=2)

        self.tree = ttk.Treeview(tree_frame, columns=("value",), selectmode="browse")
        self.tree.heading("#0", text="Key / Index")
        self.tree.heading("value", text="Value")
        self.tree.column("#0", width=300, stretch=True)
        self.tree.column("value", width=300, stretch=True)

        vsb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        # edit panel
        edit_frame = ttk.LabelFrame(pane, text="Edit Value")
        pane.add(edit_frame, weight=1)

        self.edit_key_label = ttk.Label(edit_frame, text="(select a leaf node)")
        self.edit_key_label.pack(anchor=tk.W, padx=5, pady=3)

        self.edit_text = tk.Text(edit_frame, height=6, wrap=tk.WORD)
        self.edit_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=3)

        ttk.Button(edit_frame, text="Apply", command=self.apply_edit).pack(pady=4)

        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        # node_id -> (parent_obj, key_or_index, is_leaf)
        self.node_map = {}

        # auto-open file from argv
        if len(sys.argv) > 1:
            self.load(sys.argv[1])

    # ---- file I/O ----

    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("All files", "*.*")])
        if path:
            self.load(path)

    def load(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read().strip()
            self._outer_braces = False
            try:
                self.raw_data = json.loads(text)
            except json.JSONDecodeError:
                # Handle {"..."} format: file wrapped in extra braces around a JSON string.
                if text.startswith('{') and text.endswith('}'):
                    self.raw_data = json.loads(text[1:-1])
                    self._outer_braces = True
                else:
                    raise
            self.data = deep_parse(self.raw_data)
            self.file_path = path
            self.path_label.config(text=path)
            self.build_tree()
        except Exception as e:
            messagebox.showerror("Error", str(e))

    def save_file(self):
        if not self.file_path:
            self.save_as()
            return
        self._write(self.file_path)

    def save_as(self):
        path = filedialog.asksaveasfilename(defaultextension=".tmp")
        if path:
            self.file_path = path
            self.path_label.config(text=path)
            self._write(path)

    def _write(self, path):
        try:
            output = deep_serialize(self.data, self.raw_data)
            with open(path, "w", encoding="utf-8") as f:
                if self._outer_braces:
                    # Restore the original {"..."} wrapping format.
                    f.write('{')
                    json.dump(output, f, ensure_ascii=False)
                    f.write('}')
                else:
                    json.dump(output, f, ensure_ascii=False)
            messagebox.showinfo("Saved", f"Saved to {path}")
        except Exception as e:
            messagebox.showerror("Error", str(e))

    # ---- tree building ----

    def build_tree(self):
        self.tree.delete(*self.tree.get_children())
        self.node_map.clear()
        self._add_node("", "", self.data, self.data)

    def _add_node(self, parent_id, key, value, parent_obj):
        display_key = str(key) if key != "" else "root"
        if isinstance(value, dict):
            nid = self.tree.insert(parent_id, "end", text=display_key, values=("{…}",), open=(parent_id == ""))
            self.node_map[nid] = (parent_obj, key, False)
            for k, v in value.items():
                self._add_node(nid, k, v, value)
        elif isinstance(value, list):
            nid = self.tree.insert(parent_id, "end", text=display_key, values=(f"[{len(value)} items]",), open=False)
            self.node_map[nid] = (parent_obj, key, False)
            for i, v in enumerate(value):
                self._add_node(nid, i, v, value)
        else:
            nid = self.tree.insert(parent_id, "end", text=display_key, values=(str(value),))
            self.node_map[nid] = (parent_obj, key, True)

    # ---- selection / edit ----

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        nid = sel[0]
        parent_obj, key, is_leaf = self.node_map[nid]
        if is_leaf:
            val = parent_obj[key] if isinstance(parent_obj, (dict, list)) else ""
            self.edit_key_label.config(text=f"Key: {key}")
            self.edit_text.delete("1.0", tk.END)
            self.edit_text.insert("1.0", str(val))
        else:
            self.edit_key_label.config(text=f"Key: {key}  (container — select a leaf to edit)")
            self.edit_text.delete("1.0", tk.END)

    def apply_edit(self):
        sel = self.tree.selection()
        if not sel:
            return
        nid = sel[0]
        parent_obj, key, is_leaf = self.node_map[nid]
        if not is_leaf:
            return
        raw = self.edit_text.get("1.0", tk.END).strip()
        old = parent_obj[key]
        # coerce to original type
        if isinstance(old, bool):
            new_val = raw.lower() in ("true", "1", "yes")
        elif isinstance(old, int):
            try: new_val = int(raw)
            except ValueError: new_val = raw
        elif isinstance(old, float):
            try: new_val = float(raw)
            except ValueError: new_val = raw
        else:
            new_val = raw
        parent_obj[key] = new_val
        self.tree.item(nid, values=(str(new_val),))

    # ---- search ----

    def do_search(self):
        query = self.search_var.get().lower()
        if not query:
            return
        for nid in self._all_items():
            text = self.tree.item(nid, "text").lower()
            vals = str(self.tree.item(nid, "values")).lower()
            if query in text or query in vals:
                self.tree.see(nid)
                self.tree.selection_set(nid)
                return

    def _all_items(self, parent=""):
        for child in self.tree.get_children(parent):
            yield child
            yield from self._all_items(child)

    def collapse_all(self):
        for nid in self._all_items():
            self.tree.item(nid, open=False)

    def expand_all(self):
        for nid in self._all_items():
            self.tree.item(nid, open=True)


if __name__ == "__main__":
    root = tk.Tk()
    app = PresetEditor(root)
    root.mainloop()
