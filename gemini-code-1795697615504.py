import os
import shutil
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from PIL import Image, ImageTk, ImageOps
import imagehash

SUPPORTED_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tiff', '.tif'}


class DuplicatePhotoApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Local Visual Duplicate Photo Finder")
        self.root.geometry("1080x700")
        self.root.minsize(920, 620)

        self.source_dir = tk.StringVar()
        self.dest_dir = tk.StringVar()
        self.threshold = tk.IntVar(value=5)
        self.include_subfolders = tk.BooleanVar(value=False)

        self.duplicate_groups = []  # List of dicts: {'keep': info, 'dups': [info, ...]}
        self.photo_refs = []        # Keep references to PhotoImage objects to prevent GC

        self._build_ui()

    def _build_ui(self):
        # --- Top Controls Frame ---
        top_frame = ttk.LabelFrame(self.root, text="1. Folder & Sensitivity Settings", padding=10)
        top_frame.pack(fill="x", padx=10, pady=8)

        # Source Folder
        ttk.Label(top_frame, text="Scan Folder:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(top_frame, textvariable=self.source_dir, width=60).grid(row=0, column=1, padx=5, sticky="ew")
        ttk.Button(top_frame, text="Browse...", command=self._browse_source).grid(row=0, column=2, padx=2)
        ttk.Checkbutton(top_frame, text="Include Subfolders", variable=self.include_subfolders).grid(row=0, column=3, padx=10)

        # Destination Folder
        ttk.Label(top_frame, text="Move Group To:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(top_frame, textvariable=self.dest_dir, width=60).grid(row=1, column=1, padx=5, sticky="ew")
        ttk.Button(top_frame, text="Browse...", command=self._browse_dest).grid(row=1, column=2, padx=2)

        # Similarity Threshold Slider
        ttk.Label(top_frame, text="Visual Similarity:").grid(row=2, column=0, sticky="w", pady=6)
        slider_frame = ttk.Frame(top_frame)
        slider_frame.grid(row=2, column=1, columnspan=2, sticky="w")

        self.slider = ttk.Scale(
            slider_frame, from_=0, to=14, orient="horizontal",
            variable=self.threshold, length=240, command=self._update_slider_label
        )
        self.slider.pack(side="left", padx=(5, 10))
        self.thresh_label = ttk.Label(slider_frame, text="5 (Balanced - Resized / Slight Edits)")
        self.thresh_label.pack(side="left")

        # Scan Button
        self.scan_btn = ttk.Button(top_frame, text="🔍 Scan Photos", command=self._start_scan)
        self.scan_btn.grid(row=2, column=3, padx=10, sticky="e")

        top_frame.columnconfigure(1, weight=1)

        # --- Middle Split Pane (Results List + Visual Preview) ---
        paned = ttk.PanedWindow(self.root, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=5)

        # Left: Treeview of Duplicate Groups
        left_frame = ttk.LabelFrame(paned, text="2. Detected Groups (Best Quality + Duplicates)", padding=5)
        paned.add(left_frame, weight=1)

        columns = ("file", "res", "size", "diff")
        self.tree = ttk.Treeview(left_frame, columns=columns, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Role")
        self.tree.heading("file", text="Filename")
        self.tree.heading("res", text="Resolution")
        self.tree.heading("size", text="Size")
        self.tree.heading("diff", text="Diff Score")

        self.tree.column("#0", width=110, stretch=False)
        self.tree.column("file", width=190)
        self.tree.column("res", width=85, anchor="center")
        self.tree.column("size", width=70, anchor="e")
        self.tree.column("diff", width=65, anchor="center")

        scrollbar = ttk.Scrollbar(left_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_select_item)

        # Right: Visual Comparison Preview
        right_frame = ttk.LabelFrame(paned, text="3. Visual Preview", padding=10)
        paned.add(right_frame, weight=1)

        self.preview_container = ttk.Frame(right_frame)
        self.preview_container.pack(fill="both", expand=True)

        # Best Quality Preview Box
        self.keep_label_title = ttk.Label(
            self.preview_container,
            text="BEST QUALITY (Will Move With Group)",
            font=("Arial", 10, "bold"),
            foreground="#0b6623"
        )
        self.keep_label_title.pack(pady=(0, 2))
        self.keep_img_label = ttk.Label(self.preview_container, text="Select a group on the left to preview")
        self.keep_img_label.pack(pady=4)
        self.keep_info_label = ttk.Label(self.preview_container, text="", foreground="#555")
        self.keep_info_label.pack(pady=(0, 10))

        ttk.Separator(self.preview_container, orient="horizontal").pack(fill="x", pady=5)

        # Duplicate Preview Box
        self.dup_label_title = ttk.Label(
            self.preview_container,
            text="DUPLICATE / SIMILAR (Will Move With Group)",
            font=("Arial", 10, "bold"),
            foreground="#b00020"
        )
        self.dup_label_title.pack(pady=(5, 2))
        self.dup_img_label = ttk.Label(self.preview_container, text="")
        self.dup_img_label.pack(pady=4)
        self.dup_info_label = ttk.Label(self.preview_container, text="", foreground="#555")
        self.dup_info_label.pack()

        # --- Bottom Action & Progress Bar ---
        bottom_frame = ttk.Frame(self.root, padding=(10, 6, 10, 10))
        bottom_frame.pack(fill="x")

        self.progress = ttk.Progressbar(bottom_frame, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 10))

        self.status_label = ttk.Label(bottom_frame, text="Ready.")
        self.status_label.pack(side="left", padx=(0, 12))

        self.move_all_btn = ttk.Button(
            bottom_frame, text="📁 Move All Groups to Duplicates",
            command=lambda: self._move_groups(move_all=True), state="disabled"
        )
        self.move_all_btn.pack(side="right", padx=(6, 0))

        self.move_selected_btn = ttk.Button(
            bottom_frame, text="📂 Move Selected Group",
            command=lambda: self._move_groups(move_all=False), state="disabled"
        )
        self.move_selected_btn.pack(side="right")

    def _update_slider_label(self, val):
        v = int(float(val))
        self.threshold.set(v)
        if v == 0:
            desc = "0 (Exact Visual Match Only)"
        elif v <= 4:
            desc = f"{v} (Very Strict - Minor Compression)"
        elif v <= 8:
            desc = f"{v} (Balanced - Resized / Slight Edits)"
        else:
            desc = f"{v} (Loose - Burst Shots / Crops)"
        self.thresh_label.config(text=desc)

    def _browse_source(self):
        folder = filedialog.askdirectory(title="Select Folder with Photos")
        if folder:
            self.source_dir.set(folder)
            if not self.dest_dir.get():
                self.dest_dir.set(os.path.join(folder, "Duplicates"))

    def _browse_dest(self):
        folder = filedialog.askdirectory(title="Select Duplicates Folder")
        if folder:
            self.dest_dir.set(folder)

    def _start_scan(self):
        src = self.source_dir.get().strip()
        if not src or not os.path.isdir(src):
            messagebox.showwarning("Invalid Folder", "Please select a valid source folder first.")
            return

        if not self.dest_dir.get().strip():
            self.dest_dir.set(os.path.join(src, "Duplicates"))

        self.scan_btn.config(state="disabled")
        self.move_all_btn.config(state="disabled")
        self.move_selected_btn.config(state="disabled")
        self.tree.delete(*self.tree.get_children())
        self.duplicate_groups.clear()
        self.progress["value"] = 0
        self.status_label.config(text="Collecting image files...")

        threading.Thread(target=self._scan_worker, args=(src,), daemon=True).start()

    def _scan_worker(self, src):
        dest_abs = os.path.abspath(self.dest_dir.get().strip())
        image_paths = []

        if self.include_subfolders.get():
            for root_dir, _, files in os.walk(src):
                if os.path.abspath(root_dir).startswith(dest_abs):
                    continue
                for f in files:
                    if Path(f).suffix.lower() in SUPPORTED_EXTS:
                        image_paths.append(os.path.join(root_dir, f))
        else:
            for f in os.listdir(src):
                full_p = os.path.join(src, f)
                if os.path.isfile(full_p) and Path(f).suffix.lower() in SUPPORTED_EXTS:
                    image_paths.append(full_p)

        total = len(image_paths)
        if total < 2:
            self.root.after(0, lambda: self._scan_complete([], "Not enough images found to compare."))
            return

        self.root.after(0, lambda: self.progress.config(maximum=total))

        records = []
        for idx, path in enumerate(image_paths, 1):
            try:
                with Image.open(path) as img:
                    img = ImageOps.exif_transpose(img)
                    w, h = img.size
                    phash = imagehash.phash(img)
                    file_size = os.path.getsize(path)
                    records.append({
                        "path": path,
                        "name": os.path.basename(path),
                        "width": w,
                        "height": h,
                        "pixels": w * h,
                        "size": file_size,
                        "hash": phash
                    })
            except Exception:
                pass

            if idx % 5 == 0 or idx == total:
                self.root.after(0, lambda i=idx: (
                    self.progress.config(value=i),
                    self.status_label.config(text=f"Analyzing {i}/{total} photos...")
                ))

        # Highest resolution + largest file size first = Best Quality
        records.sort(key=lambda r: (r["pixels"], r["size"]), reverse=True)

        max_dist = self.threshold.get()
        visited = set()
        groups = []

        for i in range(len(records)):
            if i in visited:
                continue
            base = records[i]
            dups = []
            for j in range(i + 1, len(records)):
                if j in visited:
                    continue
                dist = base["hash"] - records[j]["hash"]
                if dist <= max_dist:
                    visited.add(j)
                    dup_entry = dict(records[j])
                    dup_entry["dist"] = dist
                    dups.append(dup_entry)

            if dups:
                visited.add(i)
                groups.append({"keep": base, "dups": dups})

        total_files = sum(1 + len(g["dups"]) for g in groups)
        msg = f"Done! Found {len(groups)} groups ({total_files} photos total)."
        self.root.after(0, lambda: self._scan_complete(groups, msg))

    def _populate_tree(self):
        self.tree.delete(*self.tree.get_children())
        for g_idx, group in enumerate(self.duplicate_groups):
            keep = group["keep"]
            parent_id = self.tree.insert(
                "", "end", iid=f"group_{g_idx}",
                text="★ BEST",
                values=(
                    keep["name"],
                    f"{keep['width']}x{keep['height']}",
                    self._format_size(keep["size"]),
                    "Best"
                ),
                open=True
            )
            for d_idx, dup in enumerate(group["dups"]):
                self.tree.insert(
                    parent_id, "end", iid=f"dup_{g_idx}_{d_idx}",
                    text="↳ DUP",
                    values=(
                        dup["name"],
                        f"{dup['width']}x{dup['height']}",
                        self._format_size(dup["size"]),
                        f"{dup['dist']}"
                    )
                )

    def _scan_complete(self, groups, status_msg):
        self.duplicate_groups = groups
        self.scan_btn.config(state="normal")
        self.status_label.config(text=status_msg)
        self._populate_tree()

        if groups:
            self.move_all_btn.config(state="normal")
            self.move_selected_btn.config(state="normal")
            first_item = self.tree.get_children()[0]
            self.tree.selection_set(first_item)
            self._on_select_item(None)
        else:
            self.move_all_btn.config(state="disabled")
            self.move_selected_btn.config(state="disabled")

    def _get_selected_group_index(self):
        selected = self.tree.selection()
        if not selected:
            return None, 0
        iid = selected[0]
        if iid.startswith("group_"):
            return int(iid.split("_")[1]), 0
        if iid.startswith("dup_"):
            parts = iid.split("_")
            return int(parts[1]), int(parts[2])
        return None, 0

    def _on_select_item(self, _event):
        g_idx, d_idx = self._get_selected_group_index()
        if g_idx is None or g_idx >= len(self.duplicate_groups):
            return

        group = self.duplicate_groups[g_idx]
        keep_item = group["keep"]
        dup_item = group["dups"][d_idx]

        self.photo_refs.clear()
        self._render_preview(keep_item, self.keep_img_label, self.keep_info_label)
        self._render_preview(dup_item, self.dup_img_label, self.dup_info_label)

    def _render_preview(self, item, img_widget, text_widget):
        try:
            with Image.open(item["path"]) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail((320, 210))
                tk_img = ImageTk.PhotoImage(img)
                self.photo_refs.append(tk_img)
                img_widget.config(image=tk_img, text="")
        except Exception:
            img_widget.config(image="", text="[Preview Unavailable]")

        text_widget.config(
            text=f"{item['name']}  |  {item['width']}x{item['height']}  |  {self._format_size(item['size'])}"
        )

    def _move_single_file(self, src_path, dest_folder):
        if not os.path.exists(src_path):
            return False
        target_path = os.path.join(dest_folder, os.path.basename(src_path))
        counter = 1
        stem = Path(target_path).stem
        ext = Path(target_path).suffix
        while os.path.exists(target_path):
            target_path = os.path.join(dest_folder, f"{stem}_{counter}{ext}")
            counter += 1
        shutil.move(src_path, target_path)
        return True

    def _move_groups(self, move_all=True):
        if not self.duplicate_groups:
            return

        dest = self.dest_dir.get().strip() or os.path.join(self.source_dir.get().strip(), "Duplicates")
        self.dest_dir.set(dest)

        if move_all:
            target_indices = list(range(len(self.duplicate_groups)))
        else:
            g_idx, _ = self._get_selected_group_index()
            if g_idx is None:
                messagebox.showinfo("No Selection", "Please select a group first.")
                return
            target_indices = [g_idx]

        total_files = sum(
            1 + len(self.duplicate_groups[i]["dups"]) for i in target_indices
        )

        confirm = messagebox.askyesno(
            "Confirm Move",
            f"Move {total_files} photos (best quality photo + all its duplicates across "
            f"{len(target_indices)} group(s)) to:\n\n{dest}"
        )
        if not confirm:
            return

        os.makedirs(dest, exist_ok=True)
        moved_count = 0
        errors = 0

        for i in target_indices:
            group = self.duplicate_groups[i]
            all_in_group = [group["keep"]] + group["dups"]
            for item in all_in_group:
                try:
                    if self._move_single_file(item["path"], dest):
                        moved_count += 1
                except Exception:
                    errors += 1

        remaining_groups = [
            g for idx, g in enumerate(self.duplicate_groups) if idx not in set(target_indices)
        ]
        self.duplicate_groups = remaining_groups
        self._populate_tree()

        if self.duplicate_groups:
            first_item = self.tree.get_children()[0]
            self.tree.selection_set(first_item)
            self._on_select_item(None)
        else:
            self.move_all_btn.config(state="disabled")
            self.move_selected_btn.config(state="disabled")
            self.photo_refs.clear()
            self.keep_img_label.config(image="", text="Done!")
            self.dup_img_label.config(image="", text="")
            self.keep_info_label.config(text="")
            self.dup_info_label.config(text="")

        summary = f"Moved {moved_count} files to {dest}."
        if errors:
            summary += f" ({errors} files could not be moved.)"
        self.status_label.config(text=summary)
        messagebox.showinfo("Move Complete", summary)

    @staticmethod
    def _format_size(num_bytes):
        for unit in ["B", "KB", "MB", "GB"]:
            if num_bytes < 1024.0:
                return f"{num_bytes:.1f} {unit}"
            num_bytes /= 1024.0
        return f"{num_bytes:.1f} TB"


if __name__ == "__main__":
    root = tk.Tk()
    app = DuplicatePhotoApp(root)
    root.mainloop()