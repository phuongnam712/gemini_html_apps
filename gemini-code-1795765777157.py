import os
import shutil
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from PIL import Image, ImageTk, ImageOps
import imagehash

SUPPORTED_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tiff', '.tif'}


class LocalDuplicatePhotoApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Local Duplicate Photo Finder & Cleaner")
        self.root.geometry("1120x740")
        self.root.minsize(640, 420)

        self.source_dir = tk.StringVar()
        self.dest_dir = tk.StringVar()
        self.threshold = tk.IntVar(value=5)
        self.include_subfolders = tk.BooleanVar(value=False)

        # Each pair: {'best': info, 'smaller': info, 'dist': int}
        self.pairs = []
        self.thumb_refs = []    # Keep PhotoImage references alive
        self.preview_refs = []  # Keep small preview PhotoImage references alive

        self._build_scrollable_shell()
        self._build_contents()

    def _build_scrollable_shell(self):
        outer = ttk.Frame(self.root)
        outer.pack(fill="both", expand=True)

        self.v_scroll = ttk.Scrollbar(outer, orient="vertical")
        self.h_scroll = ttk.Scrollbar(outer, orient="horizontal")

        self.canvas = tk.Canvas(
            outer,
            highlightthickness=0,
            yscrollcommand=self.v_scroll.set,
            xscrollcommand=self.h_scroll.set
        )
        self.v_scroll.config(command=self.canvas.yview)
        self.h_scroll.config(command=self.canvas.xview)

        self.v_scroll.pack(side="right", fill="y")
        self.h_scroll.pack(side="bottom", fill="x")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.main_frame = ttk.Frame(self.canvas, padding=10)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.main_frame, anchor="nw")

        self.main_frame.bind("<Configure>", self._on_frame_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

    def _on_frame_configure(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        req_w = self.main_frame.winfo_reqwidth()
        self.canvas.itemconfig(self.canvas_window, width=max(event.width, req_w))

    def _on_mousewheel(self, event):
        if event.num == 4:
            self.canvas.yview_scroll(-3, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(3, "units")
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)) * 3, "units")

    def _build_contents(self):
        # --- Top Controls ---
        ctrl_box = ttk.LabelFrame(self.main_frame, text="1. Folder & Scan Settings", padding=10)
        ctrl_box.pack(fill="x", pady=(0, 8))

        ttk.Label(ctrl_box, text="Scan Folder:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(ctrl_box, textvariable=self.source_dir, width=58).grid(row=0, column=1, padx=6, sticky="ew")
        ttk.Button(ctrl_box, text="Browse...", command=self._choose_source).grid(row=0, column=2, padx=2)
        ttk.Checkbutton(ctrl_box, text="Subfolders", variable=self.include_subfolders).grid(row=0, column=3, padx=8)

        ttk.Label(ctrl_box, text="Duplicates Folder:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(ctrl_box, textvariable=self.dest_dir, width=58).grid(row=1, column=1, padx=6, sticky="ew")
        ttk.Button(ctrl_box, text="Browse...", command=self._choose_dest).grid(row=1, column=2, padx=2)

        ttk.Label(ctrl_box, text="Similarity:").grid(row=2, column=0, sticky="w", pady=4)
        sim_frame = ttk.Frame(ctrl_box)
        sim_frame.grid(row=2, column=1, columnspan=2, sticky="w")
        ttk.Scale(
            sim_frame, from_=0, to=14, orient="horizontal",
            variable=self.threshold, length=220, command=self._update_thresh_label
        ).pack(side="left", padx=(4, 8))
        self.thresh_lbl = ttk.Label(sim_frame, text="5 (Balanced)")
        self.thresh_lbl.pack(side="left")

        self.scan_btn = ttk.Button(ctrl_box, text="Scan Folder", command=self._start_scan)
        self.scan_btn.grid(row=2, column=3, padx=8, sticky="e")

        ctrl_box.columnconfigure(1, weight=1)

        # --- Middle Section: Big Thumbnails Pairs (Left) + Small Preview Pane (Right) ---
        mid_box = ttk.Frame(self.main_frame)
        mid_box.pack(fill="both", expand=True, pady=(0, 8))

        # Left: Big Thumbnails of Duplicate Pairs
        pairs_box = ttk.LabelFrame(mid_box, text="2. Duplicate Pairs (Big Thumbnails — Best Stays, Smaller Moves)", padding=8)
        pairs_box.pack(side="left", fill="both", expand=True, padx=(0, 8))

        pairs_canvas_wrap = ttk.Frame(pairs_box)
        pairs_canvas_wrap.pack(fill="both", expand=True)

        self.pairs_vbar = ttk.Scrollbar(pairs_canvas_wrap, orient="vertical")
        self.pairs_canvas = tk.Canvas(
            pairs_canvas_wrap, height=380, width=620,
            highlightthickness=0, yscrollcommand=self.pairs_vbar.set
        )
        self.pairs_vbar.config(command=self.pairs_canvas.yview)
        self.pairs_vbar.pack(side="right", fill="y")
        self.pairs_canvas.pack(side="left", fill="both", expand=True)

        self.pairs_inner = ttk.Frame(self.pairs_canvas)
        self.pairs_win = self.pairs_canvas.create_window((0, 0), window=self.pairs_inner, anchor="nw")
        self.pairs_inner.bind(
            "<Configure>",
            lambda _e: self.pairs_canvas.configure(scrollregion=self.pairs_canvas.bbox("all"))
        )
        self.pairs_canvas.bind(
            "<Configure>",
            lambda e: self.pairs_canvas.itemconfig(self.pairs_win, width=e.width)
        )

        # Right: Small Preview Pane
        preview_box = ttk.LabelFrame(mid_box, text="3. Small Preview", padding=10)
        preview_box.pack(side="right", fill="y")

        ttk.Label(preview_box, text="BEST (Stays in Folder)", font=("Arial", 9, "bold"), foreground="#0b6623").pack(anchor="w")
        self.small_best_img = ttk.Label(preview_box, text="No pair selected")
        self.small_best_img.pack(pady=(4, 2))
        self.small_best_meta = ttk.Label(preview_box, text="", wraplength=240, foreground="#444")
        self.small_best_meta.pack(anchor="w", pady=(0, 10))

        ttk.Separator(preview_box, orient="horizontal").pack(fill="x", pady=6)

        ttk.Label(preview_box, text="SMALLER (Moves to Duplicates)", font=("Arial", 9, "bold"), foreground="#b00020").pack(anchor="w")
        self.small_dup_img = ttk.Label(preview_box, text="")
        self.small_dup_img.pack(pady=(4, 2))
        self.small_dup_meta = ttk.Label(preview_box, text="", wraplength=240, foreground="#444")
        self.small_dup_meta.pack(anchor="w")

        # --- Bottom Progress & Action Buttons ---
        action_box = ttk.LabelFrame(self.main_frame, text="4. Progress & Move Action", padding=10)
        action_box.pack(fill="x")

        self.progress = ttk.Progressbar(action_box, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 6))

        bottom_row = ttk.Frame(action_box)
        bottom_row.pack(fill="x")

        self.status_lbl = ttk.Label(bottom_row, text="Select a folder and click Scan Folder.")
        self.status_lbl.pack(side="left")

        self.move_btn = ttk.Button(
            bottom_row,
            text="Move Smaller Files to Duplicates",
            command=self._move_smaller_files,
            state="disabled"
        )
        self.move_btn.pack(side="right")

    def _update_thresh_label(self, val):
        v = int(float(val))
        self.threshold.set(v)
        if v == 0:
            txt = "0 (Exact Visual Match)"
        elif v <= 4:
            txt = f"{v} (Strict)"
        elif v <= 8:
            txt = f"{v} (Balanced)"
        else:
            txt = f"{v} (Loose / Burst)"
        self.thresh_lbl.config(text=txt)

    def _choose_source(self):
        folder = filedialog.askdirectory(title="Select Folder to Scan")
        if folder:
            self.source_dir.set(folder)
            if not self.dest_dir.get().strip():
                self.dest_dir.set(os.path.join(folder, "Duplicates"))

    def _choose_dest(self):
        folder = filedialog.askdirectory(title="Select Duplicates Folder")
        if folder:
            self.dest_dir.set(folder)

    def _start_scan(self):
        src = self.source_dir.get().strip()
        if not src or not os.path.isdir(src):
            messagebox.showwarning("Missing Folder", "Please select a valid folder to scan.")
            return

        if not self.dest_dir.get().strip():
            self.dest_dir.set(os.path.join(src, "Duplicates"))

        self.scan_btn.config(state="disabled")
        self.move_btn.config(state="disabled")
        self.pairs.clear()
        self._clear_pairs_ui()
        self._clear_small_preview()
        self.progress["value"] = 0
        self.status_lbl.config(text="Scanning image files...")

        threading.Thread(target=self._scan_worker, args=(src,), daemon=True).start()

    def _scan_worker(self, src):
        dest_abs = os.path.abspath(self.dest_dir.get().strip())
        files = []

        if self.include_subfolders.get():
            for root_dir, _, names in os.walk(src):
                if os.path.abspath(root_dir).startswith(dest_abs):
                    continue
                for n in names:
                    if Path(n).suffix.lower() in SUPPORTED_EXTS:
                        files.append(os.path.join(root_dir, n))
        else:
            for n in os.listdir(src):
                p = os.path.join(src, n)
                if os.path.isfile(p) and Path(n).suffix.lower() in SUPPORTED_EXTS:
                    files.append(p)

        total = len(files)
        if total < 2:
            self.root.after(0, lambda: self._finish_scan([], "Need at least 2 photos to find duplicate pairs."))
            return

        self.root.after(0, lambda: self.progress.config(maximum=total))

        items = []
        for idx, path in enumerate(files, 1):
            try:
                with Image.open(path) as img:
                    img = ImageOps.exif_transpose(img)
                    w, h = img.size
                    phash = imagehash.phash(img)
                    size = os.path.getsize(path)
                    items.append({
                        "path": path,
                        "name": os.path.basename(path),
                        "width": w,
                        "height": h,
                        "pixels": w * h,
                        "size": size,
                        "hash": phash,
                    })
            except Exception:
                pass

            if idx % 5 == 0 or idx == total:
                self.root.after(0, lambda i=idx: (
                    self.progress.config(value=i),
                    self.status_lbl.config(text=f"Analyzing {i}/{total} photos...")
                ))

        # Order so higher-resolution / larger file size comes first ("best")
        items.sort(key=lambda x: (x["pixels"], x["size"]), reverse=True)

        max_dist = self.threshold.get()
        used = set()
        found_pairs = []

        for i in range(len(items)):
            if i in used:
                continue
            best = items[i]
            for j in range(i + 1, len(items)):
                if j in used:
                    continue
                dist = best["hash"] - items[j]["hash"]
                if dist <= max_dist:
                    used.add(i)
                    used.add(j)
                    found_pairs.append({
                        "best": best,
                        "smaller": items[j],
                        "dist": dist,
                    })
                    break

        msg = f"Scan complete: {len(found_pairs)} duplicate pair(s) found."
        self.root.after(0, lambda: self._finish_scan(found_pairs, msg))

    def _clear_pairs_ui(self):
        for w in self.pairs_inner.winfo_children():
            w.destroy()
        self.thumb_refs.clear()

    def _clear_small_preview(self):
        self.preview_refs.clear()
        self.small_best_img.config(image="", text="No pair selected")
        self.small_best_meta.config(text="")
        self.small_dup_img.config(image="", text="")
        self.small_dup_meta.config(text="")

    def _make_photo(self, path, max_size):
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail(max_size)
            return ImageTk.PhotoImage(img)

    def _finish_scan(self, found_pairs, msg):
        self.pairs = found_pairs
        self.scan_btn.config(state="normal")
        self.status_lbl.config(text=msg)
        self._clear_pairs_ui()

        if not self.pairs:
            self.move_btn.config(state="disabled")
            ttk.Label(self.pairs_inner, text="No duplicate pairs found at this similarity level.").pack(pady=20)
            return

        self.move_btn.config(state="normal")

        for idx, pair in enumerate(self.pairs):
            card = ttk.LabelFrame(self.pairs_inner, text=f"Pair #{idx + 1}  (Diff: {pair['dist']})", padding=8)
            card.pack(fill="x", pady=5, padx=2)

            row = ttk.Frame(card)
            row.pack(fill="x")

            # Big thumbnail for BEST photo (kept in original folder)
            best_col = ttk.Frame(row)
            best_col.pack(side="left", padx=(0, 16))
            ttk.Label(best_col, text="BEST (Keep)", foreground="#0b6623", font=("Arial", 9, "bold")).pack(anchor="w")
            try:
                b_img = self._make_photo(pair["best"]["path"], (220, 160))
                self.thumb_refs.append(b_img)
                b_lbl = ttk.Label(best_col, image=b_img)
            except Exception:
                b_lbl = ttk.Label(best_col, text="[No Thumbnail]")
            b_lbl.pack(pady=3)
            ttk.Label(
                best_col,
                text=f"{pair['best']['name']} ({pair['best']['width']}x{pair['best']['height']}, {self._fmt_size(pair['best']['size'])})"
            ).pack(anchor="w")

            # Big thumbnail for SMALLER photo (moved to Duplicates)
            dup_col = ttk.Frame(row)
            dup_col.pack(side="left")
            ttk.Label(dup_col, text="SMALLER (Move)", foreground="#b00020", font=("Arial", 9, "bold")).pack(anchor="w")
            try:
                s_img = self._make_photo(pair["smaller"]["path"], (220, 160))
                self.thumb_refs.append(s_img)
                s_lbl = ttk.Label(dup_col, image=s_img)
            except Exception:
                s_lbl = ttk.Label(dup_col, text="[No Thumbnail]")
            s_lbl.pack(pady=3)
            ttk.Label(
                dup_col,
                text=f"{pair['smaller']['name']} ({pair['smaller']['width']}x{pair['smaller']['height']}, {self._fmt_size(pair['smaller']['size'])})"
            ).pack(anchor="w")

            # Button to load pair into Small Preview pane
            ttk.Button(
                row, text="Small Preview",
                command=lambda p=pair: self._show_small_preview(p)
            ).pack(side="right", anchor="n")

        self._show_small_preview(self.pairs[0])

    def _show_small_preview(self, pair):
        self.preview_refs.clear()
        best = pair["best"]
        smaller = pair["smaller"]

        try:
            b_small = self._make_photo(best["path"], (110, 80))
            self.preview_refs.append(b_small)
            self.small_best_img.config(image=b_small, text="")
        except Exception:
            self.small_best_img.config(image="", text="[Preview N/A]")

        self.small_best_meta.config(
            text=f"{best['name']}\n{best['width']}x{best['height']} • {self._fmt_size(best['size'])}"
        )

        try:
            s_small = self._make_photo(smaller["path"], (110, 80))
            self.preview_refs.append(s_small)
            self.small_dup_img.config(image=s_small, text="")
        except Exception:
            self.small_dup_img.config(image="", text="[Preview N/A]")

        self.small_dup_meta.config(
            text=f"{smaller['name']}\n{smaller['width']}x{smaller['height']} • {self._fmt_size(smaller['size'])}"
        )

    def _move_smaller_files(self):
        if not self.pairs:
            return

        dest = self.dest_dir.get().strip() or os.path.join(self.source_dir.get().strip(), "Duplicates")
        self.dest_dir.set(dest)

        ok = messagebox.askyesno(
            "Move Smaller Files",
            f"Move {len(self.pairs)} smaller duplicate file(s) to:\n{dest}\n\n"
            "The best photo in each pair will stay untouched in its original folder."
        )
        if not ok:
            return

        os.makedirs(dest, exist_ok=True)
        moved = 0
        failed = 0

        for pair in self.pairs:
            src_file = pair["smaller"]["path"]
            if not os.path.exists(src_file):
                continue

            target = os.path.join(dest, os.path.basename(src_file))
            stem = Path(target).stem
            ext = Path(target).suffix
            counter = 1
            while os.path.exists(target):
                target = os.path.join(dest, f"{stem}_{counter}{ext}")
                counter += 1

            try:
                shutil.move(src_file, target)
                moved += 1
            except Exception:
                failed += 1

        self.pairs.clear()
        self._clear_pairs_ui()
        self._clear_small_preview()
        self.move_btn.config(state="disabled")

        summary = f"Moved {moved} smaller file(s) to {dest}. Best photos stayed in place."
        if failed:
            summary += f" ({failed} failed)"
        self.status_lbl.config(text=summary)
        messagebox.showinfo("Done", summary)

    @staticmethod
    def _fmt_size(num_bytes):
        for unit in ("B", "KB", "MB", "GB"):
            if num_bytes < 1024.0:
                return f"{num_bytes:.1f} {unit}"
            num_bytes /= 1024.0
        return f"{num_bytes:.1f} TB"


if __name__ == "__main__":
    root = tk.Tk()
    app = LocalDuplicatePhotoApp(root)
    root.mainloop()