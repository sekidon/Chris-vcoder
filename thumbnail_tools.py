import os
import subprocess
from PIL import Image, ImageTk, ImageDraw, ImageFont
import tkinter as tk
from tkinter import messagebox
from filename_utils import get_thumbnail_path
import sys

if hasattr(sys, '_MEIPASS'):
    SCRIPT_DIR = sys._MEIPASS
else:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

FFMPEG_PATH = os.path.join(SCRIPT_DIR, "ffmpeg.exe")

def generate_single_thumbnail(output_file, timestamp, output_path, logger=None):
    if os.path.exists(output_path):
        root = tk.Tk()
        root.withdraw()
        response = messagebox.askyesno("Overwrite Thumbnail?", f"'{os.path.basename(output_path)}' already exists. Overwrite?")
        root.destroy()
        if not response:
            if logger:
                logger(f"❌ Skipped existing: {output_path}")
            return None
    try:
        subprocess.run([
            FFMPEG_PATH, "-y", "-ss", timestamp,
            "-i", output_file,
            "-frames:v", "1",
            "-q:v", "2",
            output_path
        ], check=True)
        if logger:
            logger(f"✅ Created thumbnail at {timestamp} -> {output_path}")
        return output_path
    except Exception as e:
        if logger:
            logger(f"❌ Thumbnail generation failed: {e}")
        return None

def show_comparison_popup_batch(source_file, thumb_path, timestamp,
                                 save=False, out_dir=".", index=1,
                                 base_name="preview", logger=None):
    temp_source = os.path.join(out_dir, f"temp_src_{index}.jpg")
    try:
        generate_single_thumbnail(source_file, timestamp, temp_source, logger=logger)
    except Exception as e:
        return

    try:
        src_img = Image.open(temp_source)
        thumb_img = Image.open(thumb_path)

        draw_src = ImageDraw.Draw(src_img)
        draw_thumb = ImageDraw.Draw(thumb_img)
        font = ImageFont.load_default()

        draw_src.rectangle([0, 0, 160, 24], fill="black")
        draw_thumb.rectangle([0, 0, 180, 24], fill="black")
        draw_src.text((8, 4), "ENCODED SOURCE", fill="white", font=font)
        draw_thumb.text((8, 4), "ENCODED THUMBNAIL", fill="white", font=font)

        combined_width = src_img.width + thumb_img.width
        max_height = max(src_img.height, thumb_img.height)

        combined = Image.new("RGB", (combined_width, max_height))
        combined.paste(src_img, (0, 0))
        combined.paste(thumb_img, (src_img.width, 0))

        if save:
            combined_path = os.path.join(out_dir, f"{base_name}_comparison_{index}.jpg")
            combined.save(combined_path)

        win = tk.Toplevel()
        win.title("🖼️ Encoded Video - Frame vs Thumbnail")

        photo = ImageTk.PhotoImage(combined)
        label = tk.Label(win, image=photo)
        label.image = photo
        label.pack()

        tk.Label(win, text=f"Timestamp: {timestamp}").pack()
        tk.Button(win, text="Close", command=win.destroy).pack(pady=10)
        win.mainloop()

    except Exception as e:
        if logger:
            logger(f"❌ Comparison display error: {e}")
    finally:
        if os.path.exists(temp_source):
            try:
                os.remove(temp_source)
            except:
                pass