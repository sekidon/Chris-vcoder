# Standard Library
import os
import shutil
import threading
import subprocess
import csv
import json
import webbrowser
import re
import time
import queue
from datetime import datetime
from collections import defaultdict
from pathlib import Path


# Third-party
import ffmpeg
from plyer import notification
import watchdog.observers
import watchdog.events
import sys

# Tkinter and UI
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from tkinterdnd2 import DND_FILES, TkinterDnD
from ttkbootstrap import Style, PRIMARY, SECONDARY, SUCCESS
from tkinter import messagebox
from tkhtmlview import HTMLLabel


#Modules
from filename_utils import generate_output_filename, get_thumbnail_path
from thumbnail_tools import generate_single_thumbnail, show_comparison_popup_batch
from folder_monitor import FolderMonitor
from encode_tracker import EncodeTracker
from file_cleaner import FileCleaner
from file_mover import FileMover

try:
    from tkhtmlview import HTMLLabel, HTMLScrolledText
except ImportError:
    HTMLLabel = None
    HTMLScrolledText = None
    # You may want to add a fallback or warning here

try:
    import wmi
except ImportError:
    wmi = None

# Configuration
if hasattr(sys, '_MEIPASS'):
    SCRIPT_DIR = sys._MEIPASS  # PyInstaller bundled path
else:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))  # Dev environment

HBB_PATH = os.path.join(SCRIPT_DIR, "HandBrakeCLI.exe")
FFMPEG_PATH = os.path.join(SCRIPT_DIR, "ffmpeg.exe")

LOG_DIR = Path(os.getenv('APPDATA')) / "mRs_Video_Encoder_Pro" / "Logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

FFMPEG_LOCAL_PATH = os.path.join(SCRIPT_DIR, "ffmpeg.exe")
FFMPEG_PATH = FFMPEG_LOCAL_PATH if os.path.isfile(FFMPEG_LOCAL_PATH) else "ffmpeg"  # Assumes ffmpeg is in PATH
   
# =====  ERROR HANDLER DECORATOR  =====
def log_errors(func):
    """Decorator to standardize error handling and logging
    
    Example:
        @log_errors
        def my_method(self, arg1, arg2):
            # method implementation
    """
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            self = args[0]  # Get instance reference
            if hasattr(self, 'log'):
                self.log(f"Error in {func.__name__}: {str(e)}")
            else:
                print(f"Error in {func.__name__}: {str(e)}")
            raise
    return wrapper
    
# apply it to methods like this   @log_errors
#                                  def
# ===== END OF DECORATOR =====    


class EncoderGUI:
    SESSION_FILE = "last_session.json"
    def update_queue_progress(self, filename, resolution, percent, eta):
        """Update the progress information in the queue treeview"""
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item, "values")
            if values and values[0] == filename and values[1] == resolution:
                new_values = (filename, resolution, "Processing", f"{percent:.1f}%", eta)
                self.queue_tree.item(item, values=new_values)
                break

    QUEUE_FILE = os.path.join(SCRIPT_DIR, "queue_cache.json")

    def save_queue_state(self):
        queue_data = []
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item)["values"]
            if len(values) >= 3:
                queue_data.append(values)
        try:
            with open(self.QUEUE_FILE, "w", encoding="utf-8") as f:
                json.dump(queue_data, f, indent=2)
            self.log("📁 Queue state saved.")
        except Exception as e:
            self.log(f"⚠️ Failed to save queue state: {e}")

    def load_queue_state(self):
        """Load queue state and filter out already encoded files"""
        if os.path.exists(self.QUEUE_FILE):
            try:
                with open(self.QUEUE_FILE, "r", encoding="utf-8") as f:
                    queue_data = json.load(f)
                
                # Filter out files that are already encoded
                filtered_queue = []
                for entry in queue_data:
                    if len(entry) >= 2:  # Ensure entry has filename and resolution
                        filename, resolution = entry[:2]
                        full_path = os.path.join(self.input_path.get(), filename)
                        if not self.encode_tracker.has_encoded(full_path, resolution):
                            filtered_queue.append(entry)
                
                # Add filtered items to queue
                for entry in filtered_queue:
                    self.queue_tree.insert("", "end", values=entry)
                
                self.log(f"📁 Queue state restored - {len(filtered_queue)} items loaded")
                return len(filtered_queue) > 0  # Return True if items were loaded
                
            except Exception as e:
                self.log(f"⚠️ Failed to load queue state: {e}")
        return False

    def toggle_delete_mode(self):
        """Update deletion mode based on user selection"""
        self.file_cleaner.use_trash = (self.delete_mode.get() == "recycle")
        self.log(f"🗑️ Deletion mode set to: {'Recycle Bin' if self.file_cleaner.use_trash else 'Permanent'}")
    
    
        
    def is_file_in_queue(self, filename):
        """Check if a file is already in queue or has been encoded"""
        # Check queue first
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item)["values"]
            if values and values[0] == filename:
                return True
        
        # Check if already encoded
        full_path = os.path.join(self.input_path.get(), filename)
        for res in [r for r, v in self.res_vars.items() if v.get()]:
            if self.encode_tracker.has_encoded(full_path, res):
                return True
        
        return False

    
    def open_help_popup(self):
        """Open an advanced multi-page Help Center popup"""
        popup = tk.Toplevel(self.root)
        popup.title("📚 Help Center")
        popup.geometry("1000x700")
        popup.configure(bg=self.style.colors.bg)

        # Container frames
        menu_frame = ttk.Frame(popup)
        menu_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(10, 5), pady=10)

        content_frame = ttk.Frame(popup)
        content_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 10), pady=10)

        # Menu Buttons
        sections = {
            "Quick Start": "🚀 Quick Start.html",
            "Settings Guide": "Settings Guide.html",
            "Preset Management": "📜 Preset Management.txt",
            "Folder Monitoring": "🔄 Folder Monitoring.txt",
            "Pro Tips": "💡 Pro Tips.html",
            "Troubleshooting": "Troubleshooting.html",
            "License": "📄 License.txt",
        }

        
        def load_section(filename):
            help_path = os.path.abspath(filename)
            if os.path.exists(help_path):
                with open(help_path, "r", encoding="utf-8") as f:
                    content = f.read()
            else:
                content = f"<h2 style='color:#ff4444;'>⚠️ {filename} not found.</h2>"

            # Set the content
            viewer.set_html(content)

        for name, file in sections.items():
            ttk.Button(menu_frame, text=name, style=SECONDARY, width=20,
                       command=lambda f=file: load_section(f)).pack(pady=5, anchor="w")

        # Content Viewer
        viewer = HTMLScrolledText(
            content_frame,
            background=self.style.colors.bg,
            foreground=self.style.colors.fg,
            font=("Segoe UI", 10)
        )
        viewer.pack(fill="both", expand=True)

        # Default load (first page)
        first_file = list(sections.values())[0]
        load_section(first_file)

        # Close Button
        ttk.Button(popup, text="Close", style=SECONDARY, command=popup.destroy).pack(side=tk.BOTTOM, pady=(0, 15))
    
    def build_video_command(self, cmd, duration, res, audio_kbps):
        """Adds video bitrate or quality settings based on current mode"""
        mode = self.encoding_mode.get()
        if mode == "ConstantQuality":
            crf = int(self.crf_slider.get())
            cmd.extend(["--quality", str(crf)])
        elif mode == "TargetSize":
            # Let calc_bitrate handle the short/long determination
            video_kbps = self.calc_bitrate(duration, res, "", audio_kbps)
            cmd.extend(["--vb", str(video_kbps)])
        elif mode == "OverallBitrate":
            bitrate = self.bitrate_entry.get().strip()
            if bitrate.isdigit():
                cmd.extend(["--vb", bitrate])

    def __init__(self, root):
        self.root = root
        self.handbrake_path = HBB_PATH
        self.ffmpeg_path = FFMPEG_PATH
        self.icon_path = os.path.join(SCRIPT_DIR, "icon.ico")
        self.style = Style(theme='darkly')
        self.root.title("mRs Video Encoder Pro Beta ver. 1.2c")
        self.root.geometry("1100x800")
        self.root.minsize(900, 600)  # Set minimum window size
        self.active_processes = []  # Add this line to track all active processes
        self.user_started_encoding = False
        
        # Make the main window resizable
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        # Preset filename
        self.preset_file = "encoder_presets.json"
        self.preset_dir = os.path.join(SCRIPT_DIR, "presets")
        os.makedirs(self.preset_dir, exist_ok=True)

        # State variables
        self.input_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.encoding_mode = tk.StringVar(value="TargetSize")
        self.audio_quality = tk.StringVar(value="AAC 48k (Stereo)")  # New version Default to AAC
        self.encoder_name = tk.StringVar()
        self.gpu_device = tk.StringVar()
        self.monitor = FolderMonitor(app=self, folder=None)
        self.thread_count = tk.IntVar(value=2)
        self.theme_mode = "darkly"
        self.is_encoding = False
        self.cancel_flag = False
        self.meta_title = tk.StringVar()
        self.meta_year = tk.StringVar()
        self.generate_thumb = tk.BooleanVar(value=True)
        self.thumb_count = tk.IntVar(value=1)
        self.audio_only = tk.BooleanVar(value=False)
        self.monitor_folder = tk.BooleanVar(value=False)
        self.auto_selected_label_text = tk.StringVar(value="")
        self.rename_pattern = tk.StringVar(value="WEB-DL")
        self.branding_tag = tk.StringVar(value="mRs")
        self.encode_tracker = EncodeTracker(os.path.join(SCRIPT_DIR, "encoded.json"), logger=self.log)
        self.auto_delete = tk.BooleanVar(value=False)
        self.delete_mode = tk.StringVar(value="recycle")  # 'recycle' or 'permanent'
        self.file_cleaner = FileCleaner(logger=self.log)
        
        # Progress tracking
        self.current_task = tk.StringVar(value="Ready")
        self.progress_details = tk.StringVar(value="")
        self.progress_value = tk.DoubleVar(value=0)
        self.start_time = None
        self.total_tasks = 0
        self.completed_tasks = 0
        self.task_queue = queue.Queue()
        self.cancelled_tasks = set() 
        self.current_process = None  # [PATCHED: Track encoding process for pause/stop]
        self.active_threads = 0
        self.observer = None
        self.file_times = defaultdict(float)
        self.pause_flag = threading.Event()
        self.pause_flag.set()  # initially not paused
        self.file_mover = FileMover(logger=self.log)

        # Initialize encoders
        self.ENCODERS = self.build_encoder_options()
        self.encoder_name.set(next(iter(self.ENCODERS)))  # Set default encoder
        self.res_vars = {res: tk.BooleanVar() for res in self.get_resolution_map()}

        # Create main containers
        self.create_header()
        self.create_main_panels()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.load_session()
        self.create_footer()
        self.load_queue_state()

        self.auto_load_most_recent_preset()
        # Auto-start monitoring if enabled
        if self.input_path.get():
            self.monitor_folder.set(True)  # Force-enable monitoring flag
            self.start_folder_monitoring()
        self.setup_logging()
        
        # Load queue state after everything is initialized
        if self.load_queue_state():  # Only start encoding if items were loaded
            if not self.is_encoding and self.task_queue.qsize() > 0:
                threading.Thread(target=self.start_encoding, daemon=True).start()
        

    def ensure_log_rotated(self):
        log_path = LOG_DIR / "encode_log.csv"
        if log_path.exists() and log_path.stat().st_size > 10 * 1024 * 1024:
            self.rotate_log(log_path)

    def setup_logging(self):
        """Initialize logging"""
        self.ensure_log_rotated()

    def log(self, message):
        log_path = LOG_DIR / "encode_log.csv"
        try:
            with open(log_path, "a", encoding="utf-8") as log_file:
                log_file.write(f"{datetime.now()}, {message}\n")
        except Exception as e:
            print(f"Logging failed: {e}")
            

    def verify_encode_output(self, filepath, source_file=None):
        """Verify that an encoded file is valid and contains video streams"""
        if not os.path.exists(filepath) or os.path.getsize(filepath) == 0:
            self.log(f"⚠️ Output file missing or empty: {filepath}")
            return False
            
        # Check size ratio if source file is provided
        if source_file and os.path.exists(source_file):
            try:
                input_size = os.path.getsize(source_file)
                output_size = os.path.getsize(filepath)
                ratio = output_size / input_size
                
                if ratio < 0.01:  # If output is <1% of input size
                    self.log(f"⚠️ Suspicious size ratio ({ratio:.2%}) for {filepath}")
                    return False
            except Exception as e:
                self.log(f"⚠️ Size ratio check failed: {str(e)}")

        # Verify with ffprobe
        try:
            probe = ffmpeg.probe(filepath)
            video_streams = [s for s in probe['streams'] if s['codec_type'] == 'video']
            return len(video_streams) > 0
        except Exception as e:
            self.log(f"⚠️ FFprobe verification failed for {filepath}: {str(e)}")
            return False
        
    def safe_add_file(self, filepath):
        """Safely add a file to the processing queue with validation checks"""
        # Normalize the file path
        filepath = os.path.abspath(filepath)
        filename = os.path.basename(filepath)
        
        # First check if file is already in queue or encoded
        if self.is_file_in_queue(filename):
            self.log(f"⏭️ File already in queue or encoded: {filename}")
            return False
            
        if not filepath.lower().endswith((".mp4", ".mkv", ".mov", ".avi")):
            self.log(f"⛔ Unsupported file type: {filepath}")
            return False
            
        try:
            # Verify the file exists and is readable
            if not os.path.exists(filepath):
                self.log(f"❌ File not found: {filepath}")
                return False
                
            # Quick read check
            with open(filepath, 'rb') as f:
                if f.read(1) == b'':
                    self.log(f"⚠️ Empty file detected: {filepath}")
                    return False
                    
            # Additional stability check for large files
            if os.path.getsize(filepath) > 100 * 1024 * 1024:  # 100MB+ files
                old_size = -1
                for _ in range(3):  # Check 3 times with 1-second intervals
                    current_size = os.path.getsize(filepath)
                    if current_size == old_size:
                        break
                    old_size = current_size
                    time.sleep(1)
            
            # Auto-resolution selection
            if not any(v.get() for v in self.res_vars.values()):
                self.log("🔍 Auto-select resolution triggered: no manual resolution selected")
                try:
                    probe = ffmpeg.probe(filepath)
                    width = int(next(s for s in probe['streams'] if s['codec_type'] == 'video')['width'])
                    selected_res = None
                    if width < 1000:
                        self.res_vars["480p"].set(True)
                        selected_res = "480p"
                    elif width < 1400:
                        self.res_vars["720p"].set(True)
                        selected_res = "720p"
                    elif width < 2000:
                        self.res_vars["1080p"].set(True)
                        selected_res = "1080p"
                    else:
                        self.res_vars["2160p"].set(True)
                        selected_res = "2160p"
                    self.log(f"✅ Auto-selected resolution: {selected_res} (width={width}px)")
                except Exception as e:
                    self.log(f"⚠️ Failed to auto-select resolution: {str(e)}")
                    return False
                    
            # Add to queue
            success = self.add_file_to_queue(filepath)
            if success:
                self.log(f"✅ Added to queue: {filename}")
                self.save_queue_state()
                
                # Start encoding if not already running
                if not self.is_encoding and self.task_queue.qsize() > 0:
                    threading.Thread(target=self.start_encoding, daemon=True).start()
                
                return True
            
        except IOError as e:
            self.log(f"🔒 File access error ({filepath}): {str(e)}")
            return False

        

    def log_encoding_settings(self):
        """Log current encoding settings for debugging"""
        self.log("🔧 Encoding Settings Verification:")
        self.log(f"- Selected Encoder: {self.encoder_name.get()}")
        self.log(f"- Mode: {self.encoding_mode.get()}")
        self.log(f"- Resolutions: {[r for r, v in self.res_vars.items() if v.get()]}")
        self.log(f"- Audio Quality: {self.audio_quality.get()}")
        self.log(f"- Thread Count: {self.thread_count.get()}")
        self.log(f"[DEBUG] Trigger check: monitor={self.monitor_folder.get()} | user_started={self.user_started_encoding} | is_encoding={self.is_encoding}")

    def create_session_summary(self):
        """Create session summary file"""
        summary_path = os.path.join(self.output_path.get(), "session_summary.txt")
        try:
            selected_resolutions = [r for r, v in self.res_vars.items() if v.get()]
            total_files = len([
                f for f in os.listdir(self.input_path.get())
                if f.lower().endswith((".mp4", ".mkv", ".mov", ".avi"))
            ])
            with open(summary_path, "w", encoding="utf-8") as f:
                f.write("Session Summary\n")
                f.write(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
                f.write(f"Encoder: {self.encoder_name.get()}\n")
                f.write(f"Mode: {self.encoding_mode.get()}\n")
                f.write(f"Audio Quality: {self.audio_quality.get()}\n")
                f.write(f"Threads: {self.thread_count.get()}\n")
                f.write(f"Resolutions: {', '.join(selected_resolutions) if selected_resolutions else 'None'}\n")
                f.write(f"Total Files: {total_files}\n")
            self.log(f"📄 Session summary saved to {summary_path}")
        except Exception as e:
            self.log(f"⚠️ Failed to save session summary: {str(e)}")
    
    def build_handbrake_audio_flags(self, input_file):
        """Build HandBrake audio flags for all audio streams using global GUI setting"""
        try:
            probe = ffmpeg.probe(input_file)
            audio_streams = [s for s in probe['streams'] if s['codec_type'] == 'audio']
            if not audio_streams:
                return []

            bitrate = self.get_audio_bitrates()[self.audio_quality.get()][1]  # e.g., 128
            codec = self.get_audio_bitrates()[self.audio_quality.get()][0]    # e.g., aac or copy

            indices = [str(s['index']) for s in audio_streams]
            aencoders = ",".join([("av_aac" if codec == "aac" else "copy")] * len(indices))
            abitrate = ",".join([str(bitrate)] * len(indices))

            return [
                "--audio", ",".join(indices),
                "--aencoder", aencoders,
                "--ab", abitrate
            ]
        except Exception as e:
            self.log(f"⚠️ Failed to build HandBrake audio flags: {e}")
            return []

    # ==================== ENHANCED FOLDER MONITORING ====================
    def start_folder_monitoring(self):
        """Start folder monitoring using the external folder_monitor.py module"""
        folder = self.input_path.get()
        if self.monitor_folder.get() and folder:
            # Prevent double start
            if self.monitor.running:
                self.log("🔁 Monitor already running. Skipping restart.")
                return
            started = self.monitor.start(folder)
            if started:
                self.root.after(2000, self.monitor.event_handler.mark_initial_scan_complete)
                self.show_notification("Monitoring Active", f"Watching: {os.path.basename(folder)}")
        else:
            self.monitor.stop()
            
    def show_notification(self, title, message):
        """Show a desktop notification using plyer"""
        try:
            notification.notify(
                title=title,
                message=message,
                app_name="mRs Video Encoder",
                timeout=5  # Show for 5 seconds
            )
        except Exception as e:
            self.log(f"⚠️ Failed to show notification: {e}")
            # Fallback to messagebox if notification fails
            messagebox.showinfo(title, message)        

    # ==================== IMPROVED PRESET HANDLING ====================
   
    def update_queue_item_status(self, filename, resolution, status):
        """Update status of a specific queue item"""
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item, "values")
            if values and values[0] == filename and values[1] == resolution:
                new_values = list(values)
                if len(new_values) >= 3:
                    new_values[2] = status
                if len(new_values) >= 4:
                    new_values[3] = ""  # Clear progress
                if len(new_values) >= 5:
                    new_values[4] = ""  # Clear ETA
                self.queue_tree.item(item, values=tuple(new_values))
                break
    # ==================== NOTIFICATION SYSTEM ====================


    def duplicate_selected_preset(self):
        selected = self.preset_list.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a preset to duplicate.")
            return
        orig_name = self.preset_list.item(selected[0])['values'][0]
        orig_path = os.path.join(self.preset_dir, orig_name)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        new_name = f"Copy_of_{orig_name.replace('.json', '')}_{timestamp}.json"
        new_path = os.path.join(self.preset_dir, new_name)
        try:
            shutil.copyfile(orig_path, new_path)
            self.refresh_preset_list()
            self.log(f"📄 Duplicated preset as: {new_name}")

        except Exception as e:
            messagebox.showerror("Duplicate Error", f"Failed to duplicate preset: {e}")
    def refresh_preset_list(self):
        """Refresh the preset list in the Presets tab"""
        self.preset_list.delete(*self.preset_list.get_children())
        for file in os.listdir(self.preset_dir):
            if file.endswith(".json"):
                path = os.path.join(self.preset_dir, file)
                mod_time = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M")
                self.preset_list.insert("", "end", values=(file, mod_time))

    def load_selected_preset(self):
        """Load the selected preset from the list"""
        selected = self.preset_list.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a preset to load.")
            return
        filename = self.preset_list.item(selected[0])['values'][0]
        path = os.path.join(self.preset_dir, filename)
        if not os.path.exists(path):
            messagebox.showerror("File Missing", f"Preset file not found: {filename}")
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                preset = json.load(f)
            self.apply_preset_values(preset)
            self.log(f"✅ Loaded preset: {filename}")
            if self.monitor_folder.get() and self.input_path.get():
                self.monitor.start(self.input_path.get())
        except Exception as e:
            messagebox.showerror("Load Error", f"Failed to load preset: {e}")

    def delete_selected_preset(self):
        """Delete the selected preset from the list and filesystem"""
        selected = self.preset_list.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a preset to delete.")
            return
        filename = self.preset_list.item(selected[0])['values'][0]
        path = os.path.join(self.preset_dir, filename)
        if messagebox.askyesno("Delete Preset", f"Are you sure you want to delete '{filename}'?"):
            try:
                os.remove(path)
                self.refresh_preset_list()
                self.log(f"🗑️ Deleted preset: {filename}")
            except Exception as e:
                messagebox.showerror("Delete Error", f"Failed to delete preset: {e}")

    def rename_selected_preset(self):
        """Rename a selected preset file"""
        selected = self.preset_list.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a preset to rename.")
            return
        old_name = self.preset_list.item(selected[0])['values'][0]
        old_path = os.path.join(self.preset_dir, old_name)
        new_name = simpledialog.askstring("Rename Preset", "Enter new preset name (without .json):")
        if not new_name:
            return
        if not new_name.endswith(".json"):
            new_name += ".json"
        new_path = os.path.join(self.preset_dir, new_name)
        try:
            os.rename(old_path, new_path)
            self.refresh_preset_list()
            self.log(f"✏️ Renamed preset to: {new_name}")

            if messagebox.askyesno("Rename Again?", "Would you like to rename this preset again?"):
                rename_to = simpledialog.askstring("Rename Again", "Enter new preset name (without .json):")
                if rename_to:
                    if not rename_to.endswith(".json"):
                        rename_to += ".json"
                    renamed_path = os.path.join(self.preset_dir, rename_to)
                    os.rename(new_path, renamed_path)
                    self.refresh_preset_list()
                    self.log(f"✏️ Renamed again to: {rename_to}")
        except Exception as e:
            messagebox.showerror("Rename Error", f"Failed to rename preset: {e}")

    def show_preset_preview(self, event=None):
        """Display basic info of the selected preset"""
        selected = self.preset_list.selection()
        if not selected:
            return
        filename = self.preset_list.item(selected[0])['values'][0]
        path = os.path.join(self.preset_dir, filename)
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                preset = json.load(f)
            info = f"""
Name: {filename}
Encoder: {preset.get("encoder_name", "N/A")}
Mode: {preset.get("encoding_mode", "N/A")}
Audio: {preset.get("audio_quality", "N/A")}
Threads: {preset.get("thread_count", "N/A")}
Resolutions: {', '.join(k for k,v in preset.get("resolutions", {}).items() if v)}
"""
            self.preview_label.config(text=info.strip())
        except:
            self.preview_label.config(text="(Failed to load preset info)")
                   
    def cancel_selected_task(self):
        selected = self.queue_tree.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a task to cancel.")
            return
        for sel in selected:
            file, res, status, *rest = self.queue_tree.item(sel)["values"]
            self.queue_tree.item(sel, values=(file, res, "Cancelled", "", ""))
            self.cancelled_tasks.add((file, res))
            self.log(f"⛔ Marked for cancel: {file} ({res})")
        self.save_queue_state()

    
    def handle_drop_event(self, event):
        """Handles files dropped onto the GUI"""
        files = self.root.tk.splitlist(event.data)
        for file_path in files:
            if file_path.lower().endswith((".mp4", ".mkv", ".mov", ".avi")):
                self.safe_add_file(file_path)
                self.log(f"📥 Dropped file: {file_path}")
            else:
                self.log(f"⛔ Unsupported file type dropped: {file_path}")

    def retry_failed_task(self):
        selected = self.queue_tree.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a failed task to retry.")
            return

        for sel in selected:
            values = self.queue_tree.item(sel)["values"]
            if len(values) < 3:
                continue
            file, res, status = values[:3]
            if status != "Failed":
                continue

            full_in = os.path.join(self.input_path.get(), file)
            out_name = generate_output_filename(
                full_in,  # Changed from file to full_in
                res,
                self.encoder_name.get(),
                self.rename_pattern.get(),
                self.branding_tag.get()
            )
            full_out = os.path.join(self.output_path.get(), out_name)
            duration = self.get_duration(full_in)
            if duration:
                self.task_queue.put((file, full_in, full_out, res, duration))
                self.queue_tree.item(sel, values=(file, res, "Queued", "", ""))
                self.total_tasks += 1
                self.update_progress_display()
                self.log(f"🔁 Retrying task: {file} ({res})")

        if not self.is_encoding:
            self.start_encoding()

    def clear_completed_tasks(self):
        removed = 0
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item)["values"]
            if len(values) >= 3:
                file, res, status = values[:3]
                if status in ["Success", "Skipped", "Cancelled", "Failed"]:
                    self.queue_tree.delete(item)
                    removed += 1
        if removed:
            self.log(f"🧹 Cleared {removed} completed tasks from the queue.")
            self.save_queue_state()
        else:
            self.log("ℹ️ No completed tasks to clear.")
        
    def clear_all_tasks(self):
        """Ask for confirmation, then clear all tasks and reset encoding state"""
        confirm = messagebox.askyesno("Clear All Tasks", 
                                    "Are you sure you want to clear the entire queue and reset progress?")
        if not confirm:
            self.log("🛑 Clear All Queue canceled by user.")
            return

        # 1. Clear the visible queue in the Treeview
        for item in self.queue_tree.get_children():
            self.queue_tree.delete(item)

        # 2. Clear the internal task queue
        with self.task_queue.mutex:  # Lock the queue while clearing
            self.task_queue.queue.clear()

        # 3. Clear the cancelled tasks set
        self.cancelled_tasks.clear()

        # 4. Reset encoding state
        self.is_encoding = False
        self.cancel_flag = False
        self.completed_tasks = 0
        self.total_tasks = 0
        self.current_task.set("Ready")
        self.progress_details.set("")
        self.progress_value.set(0)
        self.progress_bar["value"] = 0

        # 5. Update button states
        self.stop_btn.config(state=tk.DISABLED)
        self.pause_btn.config(state=tk.DISABLED)
        self.start_btn.config(state=tk.NORMAL)

        # 6. Save the empty queue state
        self.save_queue_state()

        self.log("🧹 Cleared all tasks and reset encoding state.")

    def get_resolution_map(self):
        return {
            "480p": (854, 480),
            "720p": (1280, 720),
            "1080p": (1920, 1080),
            "2160p": (3840, 2160),
        }

    def get_target_sizes(self):
        """Returns size targets with resolution-specific overhead factors.
        
        Returns:
            dict: Nested dictionary with structure:
                {
                    "resolution": {
                        "short": target_mb,  # For videos ≤ 35 minutes (2100s)
                        "long": target_mb,    # For videos > 35 minutes
                        "overhead": 0.XX,    # Container overhead factor
                        "min_bitrate": XXX   # Minimum bitrate in kbps (reduced by 200kbps)
                    }
                }
        """
        return {
            "480p": {
                "short": 75,    # For videos ≤ 35 minutes
                "long": 140,    # For videos > 35 minutes
                "overhead": 0.97,
                "min_bitrate": 400  # Reduced from 500 to 400 (smaller files)
            },
            "720p": {
                "short": 140,
                "long": 275,
                "overhead": 0.96,
                "min_bitrate": 800  # Reduced from 1000 to 800
            },
            "1080p": {
                "short": 275,
                "long": 550,
                "overhead": 0.95,
                "min_bitrate": 1600  # Reduced from 2500 to 2300
            },
            "2160p": {
                "short": 550,
                "long": 1050,
                "overhead": 0.94,
                "min_bitrate": 3200  # Reduced from 6000 to 5800
            }
        }

    def get_audio_bitrates(self):
        """Returns available audio encoding options with proper handling for E-AC-3"""
        return {
            "AAC 48k (Stereo)": ("aac", 48, 2),
            "AAC 96k (Stereo)": ("aac", 96, 2),
            "AAC 128k (Stereo)": ("aac", 128, 2),  # Added channel count
            "AAC 192k (Stereo)": ("aac", 192, 2),
            "AAC 256k (Multi)": ("aac", 256, 6),   # For multichannel sources
            "Copy Original": ("copy", 0, 0)        # Fallback option
        }
        
   
    # ===== END OF NEW METHODS =====    

        def auto_select_best_encoder(self):
            """Auto-select best available encoder based on detected GPU"""
            selected_encoder_name = self.encoder_name.get()
            encoder = self.ENCODERS.get(selected_encoder_name)

            if selected_encoder_name == "Auto (Best Available)":
                detected_gpus = self.detect_gpus()
                gpu_vendors = [gpu['vendor'] for gpu in detected_gpus]
                preferred_order = [
                    ("NVIDIA", "HandBrake (NVENC x265)"),
                    ("Intel", "HandBrake (QSV x265)"),
                    ("AMD", "HandBrake (AMF x265)"),
                    ("NVIDIA", "FFmpeg (NVENC HEVC)"),
                    ("Intel", "FFmpeg (QSV HEVC)"),
                    ("Intel", "FFmpeg (QSV H.264)"),
                    ("Intel", "HandBrake (QSV x264)"),
                    ("AMD", "FFmpeg (AMF HEVC)"),
                    ("NVIDIA", "FFmpeg (NVENC H.264)"),
                    ("AMD", "FFmpeg (AMF H.264)"),

                ]
                for vendor, candidate in preferred_order:
                    if vendor in gpu_vendors and candidate in self.ENCODERS:
                        self.encoder_name.set(candidate)
                        self.auto_selected_label_text.set(f"Auto Selected: {candidate}")
                        self.log(f"[Turbo Auto] Selected GPU encoder: {candidate}")
                        return self.ENCODERS[candidate]
                for fallback in ["HandBrake (x265)", "FFmpeg (libx265)", "HandBrake (x264)", "FFmpeg (libx264)"]:
                    if fallback in self.ENCODERS:
                        self.encoder_name.set(fallback)
                        self.auto_selected_label_text.set(f"Auto Selected: {fallback}")
                        self.log(f"[Turbo Auto] No GPU. Fallback to CPU: {fallback}")
                        return self.ENCODERS[fallback]
            return encoder

        def fallback_to_cpu_encoder(self):
            """Switch encoder_name to CPU fallback if GPU unavailable"""
            fallback_candidates = ["HandBrake (x265)", "FFmpeg (libx265)", "HandBrake (x264)", "FFmpeg (libx264)"]
            for fallback in fallback_candidates:
                if fallback in self.ENCODERS:
                    self.encoder_name.set(fallback)
                    self.log(f"🔄 Switched to CPU encoder: {fallback}")
                    self.show_notification("Switched Encoder", f"No GPU detected. Using {fallback}.")
                    return True
            return False

        

        """Parse FFmpeg progress output"""
        #match = re.search(
            #r"frame=\s*(\d+).*fps=\s*([\d.]+).*time=(\d+):(\d+):(\d+).\d+.*bitrate=\s*([\d.]+)", 
            #line
        #)
        #if match:
            #hours = int(match.group(3))
            #mins = int(match.group(4))
            #secs = int(match.group(5))
            #return {
                #'frame': int(match.group(1)),
                #'fps': float(match.group(2)),
                #'hours': hours,
                #'minutes': mins,
                #'seconds': secs,
                #'bitrate': float(match.group(6)),
                #'total_seconds': hours*3600 + mins*60 + secs
           #}
        #return None

    def parse_handbrake_progress(self, line):
        """Improved HandBrake progress parsing"""
        # Final completion line
        if "Encode done!" in line:
            return {'percent': 100.0, 'current_fps': 0, 'avg_fps': 0, 'eta': "00h00m00s"}
        
        # Standard progress line
        match = re.search(
            r"Encoding: task \d+ of \d+, ([\d.]+) % \(([\d.]+) fps, avg ([\d.]+) fps, ETA (\d{2})h(\d{2})m(\d{2})s\)",
            line
        )
        if match:
            return {
                'percent': float(match.group(1)),
                'current_fps': float(match.group(2)),
                'avg_fps': float(match.group(3)),
                'eta_h': int(match.group(4)),
                'eta_m': int(match.group(5)),
                'eta_s': int(match.group(6)),
                'eta': f"{match.group(4)}h{match.group(5)}m{match.group(6)}s"
            }
        return None

    def parse_ffmpeg_progress(self, line):
        """Parse FFmpeg progress output and calculate percent completion"""
        try:
            # First try to match the standard progress line
            time_match = re.search(
                r"time=(\d+):(\d+):(\d+)\.\d+", 
                line
            )
            if time_match:
                hours = int(time_match.group(1))
                mins = int(time_match.group(2))
                secs = int(time_match.group(3))
                current_sec = hours*3600 + mins*60 + secs
                
                # Get duration from probe if not already set
                if not hasattr(self, 'current_duration'):
                    try:
                        if hasattr(self, 'current_input_file'):
                            probe = ffmpeg.probe(self.current_input_file)
                            self.current_duration = float(probe["format"]["duration"])
                    except:
                        self.current_duration = 0
                
                # Calculate percent if duration is available
                percent = 0
                if self.current_duration > 0:
                    percent = min(100, (current_sec / self.current_duration) * 100)
                
                return {
                    'percent': percent,
                    'current_fps': 0,  # Not available in basic output
                    'avg_fps': 0,     # Not available in basic output
                    'eta': self.calculate_eta(percent) if percent > 0 else "00h00m00s"
                }
                
            return None
        except Exception as e:
            self.log(f"Progress parse error: {str(e)}")
            return None

    def calculate_eta(self, percent):
        """Calculate ETA based on percent completed"""
        if not hasattr(self, 'task_start_time') or percent <= 0:
            return "00h00m00s"
        
        elapsed = time.time() - self.task_start_time
        if percent >= 100:
            return "00h00m00s"
        
        remaining = (elapsed / percent) * (100 - percent)
        hours = int(remaining // 3600)
        mins = int((remaining % 3600) // 60)
        secs = int(remaining % 60)
        return f"{hours:02d}h{mins:02d}m{secs:02d}s"

    def build_encoder_options(self):
        """Build all available encoder options including x265 and GPU variants"""
        base_encoders = {
            "Auto (Best Available)": {
                "type": "auto",
                "path": None,
                "command": None,
                "progress_parser": None
            },
            "FFmpeg (libx264)": {
                "type": "cpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-i", i, "-c:v", "libx264", "-b:v", f"{v}k",
                        *self.build_audio_flags(i),
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2", 
                        "-map", "0:v", "0:s?",
                        "-vf", f"scale={w}:{h}",
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-i", i, "-c:v", "libx264", "-crf", str(self.crf_slider.get()),
                        *self.build_audio_flags(i),
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2", 
                        "-map", "0:v", "0:s?",
                        "-vf", f"scale={w}:{h}",
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            },
            "FFmpeg (libx265)": {
                "type": "cpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        *[FFMPEG_PATH, "-i", i, "-c:v", "libx265", "-b:v", f"{v}k",
                        *self.build_audio_flags(i),
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2", 
                        "-map", "0:v", "0:s?",
                        "-vf", f"scale={w}:{h}"] +
                        self.build_ffmpeg_metadata_flags() +
                        ["-f", "matroska", o]
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        *[FFMPEG_PATH, "-i", i, "-c:v", "libx265", "-crf", str(self.crf_slider.get()),
                        *self.build_audio_flags(i),
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2", 
                        "-map", "0:v", "0:s?",
                        "-vf", f"scale={w}:{h}"] +
                        self.build_ffmpeg_metadata_flags() +
                        ["-f", "matroska", o]
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            },
            
            # CPU Encoders
            "HandBrake (x264)": {
                "type": "cpu",
                "path": HBB_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        HBB_PATH, "-i", i, "-o", o, "-e", "x264",
                        "--vb", str(v), 
                        * self.build_handbrake_audio_flags(i),
                        "--width", str(w), "--height", str(h),
                        "--non-anamorphic",
                        "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        HBB_PATH, "-i", i, "-o", o, "-e", "x264",
                        "--quality", str(self.crf_slider.get()), 
                        * self.build_handbrake_audio_flags(i),
                        "--width", str(w), "--height", str(h),
                        "--non-anamorphic",
                        "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                    ]
                },
                "progress_parser": self.parse_handbrake_progress
            },
            "HandBrake (x265)": {
                "type": "cpu",
                "path": HBB_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        HBB_PATH, "-i", i, "-o", o, "-e", "x265",  # Changed from x264 to x265
                        "--vb", str(v), 
                        * self.build_handbrake_audio_flags(i),
                        "--width", str(w), "--height", str(h),
                        "--non-anamorphic",
                        "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        HBB_PATH, "-i", i, "-o", o, "-e", "x265",
                        "--quality", str(self.crf_slider.get()), 
                        * self.build_handbrake_audio_flags(i),
                        "--width", str(w), "--height", str(h),
                        "--non-anamorphic",
                        "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                    ]
                },
                "progress_parser": self.parse_handbrake_progress
            },
        }

        # Add GPU encoders if available
        gpu_encoders = self.detect_gpu_encoders()
        return {**base_encoders, **gpu_encoders}

    def detect_gpu_encoders(self):
        """Detect available GPU encoders"""
        gpu_encoders = {}

        # Check for NVIDIA NVENC
        if self.has_encoder("hevc_nvenc"):
            gpu_encoders["FFmpeg (NVENC HEVC)"] = {
                "type": "gpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "cuda",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-hwaccel_output_format", "cuda",
                        "-i", i,
                        "-vf", f"scale_cuda={w}:{h}",
                        "-c:v", "hevc_nvenc", "-b:v", f"{v}k",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "cuda",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-hwaccel_output_format", "cuda",
                        "-i", i,
                        "-vf", f"scale_cuda={w}:{h}",
                        "-c:v", "hevc_nvenc", "-cq", str(self.crf_slider.get()), "-preset", "slow",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            }
        if self.has_encoder("h264_nvenc"):
            gpu_encoders["FFmpeg (NVENC H.264)"] = {
                "type": "gpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "cuda",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-hwaccel_output_format", "cuda",
                        "-i", i,
                        "-vf", f"scale_cuda={w}:{h}",
                        "-c:v", "h264_nvenc", "-b:v", f"{v}k",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "cuda",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-hwaccel_output_format", "cuda",
                        "-i", i,
                        "-vf", f"scale_cuda={w}:{h}",
                        "-c:v", "h264_nvenc", "-cq", str(self.crf_slider.get()), "-preset", "slow",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            }
        # AMD AMF
        if self.has_encoder("hevc_amf"):
            gpu_encoders["FFmpeg (AMF HEVC)"] = {
                "type": "gpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "auto",
                        "-i", i,
                        "-vf", f"scale={w}:{h}",
                        "-c:v", "hevc_amf", "-b:v", f"{v}k",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "auto",
                        "-i", i,
                        "-vf", f"scale={w}:{h}",
                        "-c:v", "hevc_amf", "-quality", "quality", "-qp_i", "18", "-qp_p", "20",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            }
        if self.has_encoder("h264_amf"):
            gpu_encoders["FFmpeg (AMF H.264)"] = {
                "type": "gpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "auto",
                        "-i", i,
                        "-vf", f"scale={w}:{h}",
                        "-c:v", "h264_amf", "-b:v", f"{v}k",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "auto",
                        "-i", i,
                        "-vf", f"scale={w}:{h}",
                        "-c:v", "h264_amf", "-quality", "quality", "-qp_i", "18", "-qp_p", "20",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            }
        # Intel QSV
        if self.has_encoder("hevc_qsv"):
            gpu_encoders["FFmpeg (QSV HEVC)"] = {
                "type": "gpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "qsv",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-i", i,
                        "-vf", f"scale_qsv={w}:{h}",
                        "-c:v", "hevc_qsv", "-b:v", f"{v}k",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "qsv",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-i", i,
                        "-vf", f"scale_qsv={w}:{h}",
                        "-c:v", "hevc_qsv", "-global_quality", str(self.crf_slider.get()), "-preset", "slow",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0", "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            }
        
        if self.has_encoder("h264_qsv"):
            gpu_encoders["FFmpeg (QSV H.264)"] = {
                "type": "gpu",
                "path": FFMPEG_PATH,
                "command": {
                    "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "qsv",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-i", i,
                        "-vf", f"scale_qsv={w}:{h}",
                        "-c:v", "h264_qsv", "-b:v", f"{v}k",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0",
                        "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ],
                    "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                        FFMPEG_PATH, "-hwaccel", "qsv",
                        "-hwaccel_device", str(gpu) if gpu is not None else "0",
                        "-i", i,
                        "-vf", f"scale_qsv={w}:{h}",
                        "-c:v", "h264_qsv", "-global_quality", str(self.crf_slider.get()), "-preset", "slow",
                        "-c:a", a[0], "-b:a", f"{a[1]}k" if a[0] == "aac" else "0",
                        "-ar", "48000", "-ac", "2",
                        "-map", "0:v", "0:s?",
                        *self.build_audio_flags(i),
                        "-f", "matroska", o
                    ]
                },
                "progress_parser": self.parse_ffmpeg_progress
            }
        
        # [GPT NEW] HandBrake GPU Encoders (NVENC, QSV, AMF)

        gpu_encoders["HandBrake (NVENC x265)"] = {
            "type": "gpu",
            "path": HBB_PATH,
            "command": {
                "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "nvenc_h265",
                    "--vb", str(v), 
                    * self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]), "--width", str(w), "--height", str(h),
                    "--non-anamorphic", "--subtitle", "scan",
                    "--all-subtitles", "--subtitle-default=1"
                ],
                "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "nvenc_h265",
                    "--quality", str(self.crf_slider.get()), 
                    * self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]), "--width", str(w), "--height", str(h),
                    "--non-anamorphic", "--subtitle", "scan",
                    "--all-subtitles", "--subtitle-default=1"
                ]
            },
            "progress_parser": self.parse_handbrake_progress
        }

        gpu_encoders["HandBrake (QSV x265)"] = {
            "type": "gpu",
            "path": HBB_PATH,
            "command": {
                "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "qsv_h265",
                    "--vb", str(v), "--enable-qsv", 
                    *self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]), "--width", str(w), "--height", str(h),
                    "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                ],
                "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "qsv_h265",
                    "--quality", str(self.crf_slider.get()), "--enable-qsv", 
                    *self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]), "--width", str(w), "--height", str(h),
                    "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                ]
            },
            "progress_parser": self.parse_handbrake_progress
        }

        gpu_encoders["HandBrake (AMF x265)"] = {
            "type": "gpu",
            "path": HBB_PATH,
            "command": {
                "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "amf_h265",
                    "--vb", str(v), 
                    * self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]), "--width", str(w), "--height", str(h),
                    "--non-anamorphic", "--subtitle", "scan",
                    "--all-subtitles", "--subtitle-default=1"
                ],
                "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "amf_h265",
                    "--quality", str(self.crf_slider.get()), 
                    * self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]), "--width", str(w), "--height", str(h),
                    "--non-anamorphic", "--subtitle", "scan",
                    "--all-subtitles", "--subtitle-default=1"
                ]
            },
            "progress_parser": self.parse_handbrake_progress
        }
        
        gpu_encoders["HandBrake (QSV x264)"] = {
            "type": "gpu",
            "path": HBB_PATH,
            "command": {
                "TargetSize": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "qsv_h264",
                    "--vb", str(v), "--enable-qsv",
                    *self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]),
                    "--width", str(w), "--height", str(h),
                    "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                ],
                "ConstantQuality": lambda i, o, v, a, w, h, gpu=None: [
                    HBB_PATH, "-i", i, "-o", o, "-e", "qsv_h264",
                    "--quality", str(self.crf_slider.get()), "--enable-qsv",
                    *self.build_handbrake_audio_flags(i),
                    "--ab", str(a[1]),
                    "--width", str(w), "--height", str(h),
                    "--subtitle", "scan", "--all-subtitles", "--subtitle-default=1"
                ]
            },
            "progress_parser": self.parse_handbrake_progress
        }
        return gpu_encoders

    def has_encoder(self, encoder_name):
        """Check if FFmpeg supports a given encoder"""
        try:
            result = subprocess.run(
            [FFMPEG_PATH, "-encoders"],
            capture_output=True,
            text=True,
            encoding='utf-8',  # Add this
            errors='replace',  # Add this
            creationflags=subprocess.CREATE_NO_WINDOW
        )
            return encoder_name in result.stdout
        except:
            return False

    def check_encoder_available(self):
        encoder = self.ENCODERS.get(self.encoder_name.get())
        if not encoder:
            messagebox.showerror("Encoder Error", f"Encoder not found: {self.encoder_name.get()}")
            return False

        missing_files = []

        if encoder["path"] == HBB_PATH and not os.path.exists(HBB_PATH):
            missing_files.append(f"HandBrakeCLI.exe ({HBB_PATH})")

        if encoder["path"] == FFMPEG_PATH and not os.path.exists(FFMPEG_PATH):
            missing_files.append(f"ffmpeg.exe ({FFMPEG_PATH})")

        if missing_files:
            missing_list = "\n".join(missing_files)
            messagebox.showerror(
                "Missing Required Files",
                f"The following required files are missing:\n{missing_list}\n\n"
                "Please reinstall or verify your installation."
            )
            sys.exit(1)

        return True

    def build_ffmpeg_metadata_flags(self):
        """Build metadata flags with proper escaping"""
        flags = []
        if self.meta_title.get():
            # Escape special characters for command line
            title = self.meta_title.get().replace('"', '\\"')
            flags += ["-metadata", f'title="{title}"']
        if self.meta_year.get():
            flags += ["-metadata", f'year={self.meta_year.get()}']
        return flags
    def build_audio_flags(self, input_file):
        """Build flags to handle multiple audio streams"""
        try:
            probe = ffmpeg.probe(input_file)
            audio_streams = [s for s in probe['streams'] if s['codec_type'] == 'audio']
            flags = []
            for idx, stream in enumerate(audio_streams):
                flags.extend(["-map", f"0:a:{idx}"])
                flags.extend(["-c:a", self.audio_quality.get().split()[0].lower()])  # e.g., aac
                flags.extend(["-b:a", f"{self.get_audio_bitrates()[self.audio_quality.get()][1]}k"])
                flags.extend(["-ar", "48000", "-ac", "2"])  # standard stereo downmix
            return flags
        except Exception as e:
            self.log(f"⚠️ Failed to build audio flags: {e}")
            return []

    def generate_thumbnails(self, encoded_file, output_base, duration):
        """Generate multiple thumbnails evenly spaced throughout the encoded video."""
        try:
            if not os.path.exists(encoded_file):
                self.log(f"⚠️ Encoded file not found for thumbnails: {encoded_file}")
                return

            if not os.path.exists(self.ffmpeg_path):
                self.log("⚠️ FFmpeg not found - thumbnail generation disabled")
                return

            count = max(1, self.thumb_count.get())
            interval = duration / (count + 1)
            
            def generate_thumb(i):
                timestamp = int((i + 1) * interval)
                hh = timestamp // 3600
                mm = (timestamp % 3600) // 60
                ss = timestamp % 60
                ts = f"{hh:02}:{mm:02}:{ss:02}"
                
                try:
                    thumb_base = os.path.splitext(os.path.basename(output_base))[0]
                    out_path = os.path.join(self.output_path.get(), f"{thumb_base}_thumb_{i+1}.jpg")
                    
                    # Verify file still exists before generating thumbnail
                    if not os.path.exists(encoded_file):
                        self.log(f"⚠️ Encoded file disappeared before thumbnail generation: {encoded_file}")
                        return
                        
                    subprocess.run([
                        self.ffmpeg_path,
                        "-y",  # Overwrite without asking
                        "-ss", ts,
                        "-i", encoded_file,
                        "-frames:v", "1",
                        "-q:v", "2",
                        out_path
                    ], check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                    
                    self.log(f"📸 Saved thumbnail: {out_path}")
                    
                except subprocess.CalledProcessError as e:
                    self.log(f"❌ Thumbnail generation failed for {encoded_file}: {e}")
                except Exception as e:
                    self.log(f"❌ Error generating thumbnail {i+1}: {str(e)}")
            
            # Create and start all thumbnail threads
            threads = []
            for i in range(count):
                t = threading.Thread(target=generate_thumb, args=(i,), daemon=True)
                t.start()
                threads.append(t)
                
            # Wait for all threads to complete with timeout
            for t in threads:
                t.join(timeout=60)  # Max 1 minute for all thumbnails
                
        except Exception as e:
            self.log(f"❌ Thumbnail generation failed: {e}")
            
    def extract_base_name(self, filename):
        """Extract base filename up to SxxExx if present, else strip extension"""
        match = re.search(r'(.+?S\d{2}E\d{2})', filename, re.IGNORECASE)
        if match:
            return match.group(1)
        return os.path.splitext(filename)[0]

    def add_file_to_queue(self, full_in):
        # Make sure we have the absolute path
        full_in = os.path.abspath(full_in)
        filename = os.path.basename(full_in)
        
        # First check if this exact file/resolution combo is already in queue
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item)["values"]
            if values and values[0] == filename:
                # Check if any of the resolutions match
                res = values[1]
                if self.res_vars[res].get():
                    self.log(f"⏭️ File/resolution combo already in queue: {filename} ({res})")
                    return False
            
        duration = self.get_duration(full_in)
        
        if not duration:
            self.log(f"❌ Could not process {filename} - invalid duration")
            return False

        # Get source resolution
        try:
            probe = ffmpeg.probe(full_in)
            src_width = int(next(s for s in probe['streams'] if s['codec_type'] == 'video')['width'])
        except Exception as e:
            self.log(f"⚠️ Failed to get resolution for {filename}: {e}")
            return False

        for res in [r for r, v in self.res_vars.items() if v.get()]:
            target_width, height = self.get_resolution_map()[res]
            if res == "1080p":
                if src_width < 1920:
                    self.log(f"⚠️ Skipping 1080p for {filename} (source is {src_width}px wide, less than 1920)")
                    continue
            # Allow encoding to 2160p if width is at least 3840
            elif res == "2160p":
                if src_width < 3840:
                    self.log(f"⚠️ Skipping 2160p for {filename} (source is {src_width}px wide, less than 3840)")
                    continue
            elif target_width > src_width:
                self.log(f"⚠️ Skipping {res} for {filename} (source is {src_width}px wide)")
                continue

            width, height = self.get_resolution_map()[res]
            base_name = self.extract_base_name(filename)
            out_name = generate_output_filename(
                full_in,  # Changed from filename to full_in to pass full path
                res,
                self.encoder_name.get(),
                self.rename_pattern.get(),
                self.branding_tag.get()
            )
            full_out = os.path.join(self.output_path.get(), out_name)
            
            if self.encode_tracker.has_encoded(full_in, res):
                self.log(f"⚠️ Already encoded, skipping: {filename}")
                return False

            
            # Skip if output exists and is newer
            if os.path.exists(full_out) and os.path.getmtime(full_out) > os.path.getmtime(full_in):
                self.queue_tree.insert("", "end", values=(filename, res, "Skipped"))
                continue

            # Add task to queue - using the verified full_in path
            self.task_queue.put((filename, full_in, full_out, res, duration))
            self.queue_tree.insert("", "end", values=(filename, res, "Queued", "", ""))
        
        return True

    def get_duration(self, filepath):
        filepath = os.path.abspath(filepath)
        self.log(f"[Duration Check] Checking file: {filepath}")
        
        if not os.path.isfile(filepath):
            self.log(f"❌ File not found or inaccessible: {filepath}")
            return None
        
        try:
            # First try with ffmpeg.probe
            probe = ffmpeg.probe(filepath)
            duration = float(probe["format"]["duration"])
            self.log(f"[Duration Check] Got duration via ffmpeg.probe: {duration}s")
            return duration
        except Exception as e:
            self.log(f"⚠️ Primary duration probe failed for {os.path.basename(filepath)}: {str(e)}")

            # Try fallback ffmpeg method
            try:
                cmd = [
                    FFMPEG_PATH,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    filepath
                ]
                result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                stderr_output = result.stderr.strip()
                stdout_output = result.stdout.strip()

                self.log(f"[DEBUG] ffmpeg stderr:\n{stderr_output}")
                self.log(f"[DEBUG] ffmpeg stdout:\n{stdout_output}")

                if stdout_output:
                    duration = float(stdout_output)
                    self.log(f"[Duration Check] Got duration via fallback method: {duration}s")
                    return duration

            except Exception as e2:
                self.log(f"❌ Fallback duration check failed for {os.path.basename(filepath)}: {str(e2)}")

        return None

    def calc_bitrate(self, duration, resolution, size_type, audio_kbps):
        """Precise bitrate calculation accounting for container overhead.
        
        Args:
            duration: Video length in seconds
            resolution: Target resolution (e.g. "480p")
            size_type: "short" or "long" duration
            audio_kbps: Audio bitrate in kbps
            
        Returns:
            int: Video bitrate in kbps
        """
        # Change threshold from 21 minutes (1260s) to 35 minutes (2100s)
        short_or_long = "short" if duration <= 2100 else "long"
        targets = self.get_target_sizes()[resolution]
        size_mb = targets[short_or_long]  # Use the determined size type
        overhead = targets["overhead"]
        min_bitrate = targets["min_bitrate"]
        
        # Rest of the calculation remains the same
        total_kilobits = size_mb * 8192
        audio_kilobits = audio_kbps * duration
        available_video_kilobits = (total_kilobits * overhead) - audio_kilobits
        video_kbps = max(int(available_video_kilobits / duration), min_bitrate)
        
        self.log(f"""
        [Bitrate Calculation] {resolution} {short_or_long}
        - Duration: {duration}s ({duration/60:.1f} min)
        - Target Size: {size_mb}MB
        - Audio: {audio_kbps}kbps (total {audio_kilobits/8192:.1f}MB)
        - Overhead: {overhead*100:.1f}% (reserved {total_kilobits*(1-overhead)/8192:.1f}MB)
        - Available for video: {available_video_kilobits/8192:.1f}MB
        - Minimum bitrate: {min_bitrate}kbps
        - Calculated: {video_kbps}kbps
        """)
        
        return video_kbps

    def browse_input(self):
        path = filedialog.askdirectory()
        if path:
            # Store the absolute path
            abs_path = os.path.abspath(path)
            self.input_path.set(abs_path)
            self.input_entry.delete(0, tk.END)
            self.input_entry.insert(0, abs_path)
            if self.monitor_folder.get():
                self.start_folder_monitoring()

    def browse_output(self):
        path = filedialog.askdirectory()
        if path:
            self.output_path.set(path)
            self.output_entry.delete(0, tk.END)
            self.output_entry.insert(0, path)

    
    # [GPT NEW] Consolidated process termination method
    def terminate_process_tree(self, proc):
        """More reliable process termination"""
        try:
            import psutil
            parent = psutil.Process(proc.pid)
            for child in parent.children(recursive=True):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            parent.kill()
            self.log(f"🔪 Terminated process tree for PID: {proc.pid}")
        except ImportError:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except:
                proc.kill()
        except Exception as e:
            self.log(f"⚠️ Failed to terminate process {proc.pid}: {e}")


    def toggle_pause(self):
            if self.pause_flag.is_set():
                self.pause_flag.clear()
                self.pause_btn.config(text="Resume")
                self.log("Encoding paused...")
            
            else:
                self.pause_flag.set()
                self.pause_btn.config(text="Pause")
                self.log("Encoding resumed.")
            # [PATCHED: Resume process using psutil]
            if self.current_process:
                try:
                    import psutil
                    p = psutil.Process(self.current_process.pid)
                    p.resume()
                    for child in p.children(recursive=True):
                        child.resume()
                except Exception as e:
                    self.log(f"⚠️ Failed to resume process: {e}")

    def log(self, message):
        if not hasattr(self, 'log_text'):
            print(message)  # fallback to console
            return
        try:
            self.log_text.config(state=tk.NORMAL)
            self.log_text.insert(tk.END, message + "\n")
            self.log_text.see(tk.END)
            self.log_text.config(state=tk.DISABLED)
        except Exception as e:
            print(f"[Log Fallback] {message} (log_text error: {e})")

    
    # [GPT PATCH] Consolidated preset application method
    def apply_preset_values(self, preset):
        self.input_path.set(preset.get("input_path", ""))
        self.output_path.set(preset.get("output_path", ""))
        self.monitor_folder.set(preset.get("monitor_folder", False))
        self.encoding_mode.set(preset.get("encoding_mode", "TargetSize"))
        self.audio_quality.set(preset.get("audio_quality", "AAC 128k (Stereo)"))
        self.encoder_name.set(preset.get("encoder_name", list(self.ENCODERS.keys())[0]))
        self.thread_count.set(preset.get("thread_count", 2))
        self.meta_title.set(preset.get("meta_title", ""))
        self.meta_year.set(preset.get("meta_year", ""))
        self.generate_thumb.set(preset.get("generate_thumb", True))
        self.audio_only.set(preset.get("audio_only", False))
        for res, val in preset.get("resolutions", {}).items():
            if res in self.res_vars:
                self.res_vars[res].set(val)


    def save_preset(self):
        preset = {
            "input_path": self.input_path.get(),
            "output_path": self.output_path.get(),
            "encoding_mode": self.encoding_mode.get(),
            "audio_quality": self.audio_quality.get(),
            "encoder_name": self.encoder_name.get(),
            "thread_count": self.thread_count.get(),
            "monitor_folder": self.monitor_folder.get(),
            "resolutions": {res: var.get() for res, var in self.res_vars.items()},
            "meta_title": self.meta_title.get(),
            "meta_year": self.meta_year.get(),
            "generate_thumb": self.generate_thumb.get(),
            "audio_only": self.audio_only.get()
        }
        save_path = os.path.join(self.preset_dir, "last_used.json")
        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(preset, f, indent=2)
        self.log(f"Preset saved to {save_path}")
        
    def load_preset(self):
        """Load settings from a preset file"""
        if not os.path.exists(self.preset_file):
            messagebox.showwarning("No Preset", "Preset file not found")
            return
        try:
            with open(self.preset_file, "r", encoding="utf-8") as f:
                preset = json.load(f)
            self.apply_preset_values(preset)
            self.log("⚙️ Preset loaded successfully")
        except Exception as e:
            messagebox.showerror("Load Error", f"Failed to load preset: {str(e)}")    

    
    def auto_load_most_recent_preset(self):
        """Automatically load the most recently modified preset"""
        if not os.path.exists(self.preset_dir):
            return
        json_files = [f for f in os.listdir(self.preset_dir) if f.endswith(".json")]
        if not json_files:
            return
        latest_file = max(json_files, key=lambda f: os.path.getmtime(os.path.join(self.preset_dir, f)))
        full_path = os.path.join(self.preset_dir, latest_file)
        try:
            with open(full_path, "r", encoding="utf-8") as f:
                preset = json.load(f)
            self.apply_preset_values(preset)
            self.log(f"📂 Auto-loaded most recent preset: {latest_file}")
        except Exception as e:
            self.log(f"⚠️ Failed to auto-load preset: {str(e)}")

    def start_encoding(self):
        self.cancel_flag = False
        self.active_processes = []  # Clear previous processes
        
        if self.is_encoding:
            return

        if not self.input_path.get():
            messagebox.showerror("Error", "Please set an input directory first")
            return
            
        if not os.path.isdir(self.input_path.get()):
            messagebox.showerror("Error", f"Input directory does not exist: {self.input_path.get()}")
            return

        if not self.check_encoder_available():
            return

        # Initialize encoding state
        self.is_encoding = True
        self.start_time = time.time()
        self.completed_tasks = 0
        self.total_tasks = 0  # Will be calculated when adding files
        self.progress_value.set(0)
        
        # Set user_started_encoding flag
        self.user_started_encoding = False  # Only set to True when manually started
        

        # Add all valid files to queue
        valid_files = []
        for file in os.listdir(self.input_path.get()):
            if file.lower().endswith((".mp4", ".mkv", ".mov", ".avi")):
                full_path = os.path.join(self.input_path.get(), file)
                if self.get_duration(full_path):  # Only add files with readable duration
                    valid_files.append(file)
        
        if not valid_files:
            self.log("⚠️ No valid video files found in input folder")
            messagebox.showwarning("No Files", "No valid video files found in input folder")
            self.finish_encoding()
            return
        
        # Add files to queue
        for file in valid_files:
            self.add_file_to_queue(os.path.join(self.input_path.get(), file))
        
        # Calculate total tasks after queue is populated
        self.total_tasks = self.task_queue.qsize()
        
        if self.total_tasks == 0:
            self.log("⚠️ No encoding tasks created - check file formats and durations")
            messagebox.showwarning("No Tasks", "No encoding tasks could be created")
            self.finish_encoding()
            return
        
        # Start worker threads
        self.active_threads = min(self.thread_count.get(), self.total_tasks)
        for _ in range(self.active_threads):
            threading.Thread(target=self.worker_thread, daemon=True).start()
        
        self.log(f"📦 Started encoding with {self.active_threads} threads")
        self.current_task.set(f"Encoding started with {self.active_threads} threads")
        self.progress_details.set(f"Total tasks: {self.total_tasks}")

        # 👇 ADD THIS
        selected_encoder = self.ENCODERS.get(self.encoder_name.get())
        if selected_encoder and selected_encoder["type"] == "gpu":
            gpus = self.detect_gpus()
            if not gpus:
                self.log("⚠️ No GPU detected. Falling back to CPU encoder.")
                # Try switching to a CPU encoder
                fallback_candidates = ["HandBrake (x265)", "FFmpeg (libx265)", "HandBrake (x264)", "FFmpeg (libx264)"]
                for fallback in fallback_candidates:
                    if fallback in self.ENCODERS:
                        self.encoder_name.set(fallback)
                        self.log(f"🔄 Switched to CPU encoder: {fallback}")
                        # 👇 ADD THIS to show a notification
                        self.show_notification("Switched Encoder", f"No GPU detected. Switched to {fallback}.")
                        break
                else:
                    messagebox.showerror("Error", "No available CPU encoders found. Please check your setup.")
                    return

        # Then continue normal setup
        self.start_btn.config(state=tk.DISABLED)
        self.cancel_flag = False
        self.is_encoding = True
        self.start_time = time.time()
        self.completed_tasks = 0
        self.progress_value.set(0)
        self.stop_btn.config(state=tk.NORMAL)
        self.pause_btn.config(state=tk.NORMAL)
        self.log("🔧 Encoding Session Started:")
        self.log(f"- Encoder: {self.encoder_name.get()}")
        self.log(f"- Mode: {self.encoding_mode.get()}")
        self.log(f"- Audio Quality: {self.audio_quality.get()}")
        self.log(f"- Threads: {self.thread_count.get()}")
        selected_resolutions = [r for r, v in self.res_vars.items() if v.get()]
        self.log(f"- Resolutions: {', '.join(selected_resolutions) if selected_resolutions else 'None'}")
        

        
        # Create output directory if needed
        if not os.path.exists(self.output_path.get()):
            os.makedirs(self.output_path.get())

        # Start folder monitoring if enabled
        if self.monitor_folder.get():
            self.start_folder_monitoring()

        # Add all files to queue
        files = [f for f in os.listdir(self.input_path.get()) if f.lower().endswith((".mp4", ".mkv", ".mov", ".avi"))]
        self.total_tasks = len(files) * len([r for r, v in self.res_vars.items() if v.get()])
        
        for file in files:
            self.add_file_to_queue(file)

        # Start worker threads
        queue_size = self.task_queue.qsize()
        if queue_size == 0:
            self.log("⚠️ No tasks found in queue — waiting for new files.")
        else:
            self.active_threads = min(self.thread_count.get(), queue_size)
           

    def worker_thread(self):
        while not self.cancel_flag:
            try:
                # Check FFmpeg availability if thumbnails are enabled
                if self.generate_thumb.get() and not os.path.exists(self.ffmpeg_path):
                    self.log("⚠️ FFmpeg not found - disabling thumbnail generation")
                    self.generate_thumb.set(False)

                selected_encoder_name = self.encoder_name.get()
                encoder = self.ENCODERS.get(selected_encoder_name)
                encoder_name = selected_encoder_name

                # Auto-select logic
                if selected_encoder_name == "Auto (Best Available)":
                    detected_gpus = self.detect_gpus()
                    gpu_vendors = [gpu['vendor'] for gpu in detected_gpus]
                    preferred_order = [
                        ("NVIDIA", "HandBrake (NVENC x265)"),
                        ("Intel", "HandBrake (QSV x265)"),
                        ("AMD", "HandBrake (AMF x265)"),
                        ("NVIDIA", "FFmpeg (NVENC HEVC)"),
                        ("Intel", "FFmpeg (QSV HEVC)"),
                        ("Intel", "FFmpeg (QSV H.264)"),
                        ("Intel", "HandBrake (QSV x264)"),
                        ("AMD", "FFmpeg (AMF HEVC)"),
                        ("NVIDIA", "FFmpeg (NVENC H.264)"),
                        ("AMD", "FFmpeg (AMF H.264)"),
                    ]
                    for vendor, candidate in preferred_order:
                        if vendor in gpu_vendors and candidate in self.ENCODERS:
                            encoder_name = candidate
                            encoder = self.ENCODERS[candidate]
                            self.auto_selected_label_text.set(f"Auto Selected: {encoder_name}")
                            self.log(f"[Turbo Auto] Selected GPU encoder: {encoder_name}")
                            break
                    if not encoder:
                        for fallback in ["HandBrake (x265)", "FFmpeg (libx265)", "HandBrake (x264)", "FFmpeg (libx264)"]:
                            if fallback in self.ENCODERS:
                                encoder_name = fallback
                                encoder = self.ENCODERS[fallback]
                                self.auto_selected_label_text.set(f"Auto Selected: {encoder_name}")
                                self.log(f"[Turbo Auto] No GPU available. Falling back to CPU encoder: {encoder_name}")
                                break

                audio_name, audio_kbps, _ = self.get_audio_bitrates()[self.audio_quality.get()]
                mode = self.encoding_mode.get()
                gpu_device = None
                if encoder["type"] == "gpu":
                    try:
                        gpu_device = self.gpu_device_combo.current()
                        selected_gpu_info = self.gpu_device_combo.get()
                        self.log(f"🎮 Using GPU device: {selected_gpu_info}")
                    except Exception as e:
                        self.log(f"⚠️ GPU device info not available: {e}")
                        gpu_device = 0

                while not self.cancel_flag:
                    try:
                        # Wait for a short time if queue is empty to allow new tasks to be added
                        try:
                            filename, full_in, full_out, res, duration = self.task_queue.get(timeout=1.0)
                        except queue.Empty:
                            # If queue is empty but we're still in encoding mode, continue checking
                            if self.is_encoding:
                                continue
                            else:
                                break
                        
                        # Skip cancelled tasks
                        if (filename, res) in self.cancelled_tasks:
                            self.log(f"⏭️ Skipping cancelled task: {filename} ({res})")
                            self.update_queue_item_status(filename, res, "Cancelled")
                            self.task_queue.task_done()
                            continue
                        
                        # Verify the input file still exists
                        if not os.path.exists(full_in):
                            self.log(f"❌ File disappeared since queuing: {full_in}")
                            self.update_queue_item_status(filename, res, "Failed")
                            self.task_queue.task_done()
                            continue
                        
                        self.current_filename = filename
                        self.current_resolution = res
                        width, height = self.get_resolution_map()[res]

                        if mode == "TargetSize":
                            short_or_long = "short" if duration <= 1260 else "long"
                            video_kbps = self.calc_bitrate(duration, res, short_or_long, audio_kbps)
                        else:
                            video_kbps = 0

                        self.pause_flag.wait()

                        if self.audio_only.get():
                            if audio_name == "copy":
                                cmd = [FFMPEG_PATH, "-i", full_in, "-vn", "-c:a", "copy", full_out]
                            else:
                                cmd = [
                                    FFMPEG_PATH, "-i", full_in, "-vn",
                                    "-c:a", audio_name,
                                    "-b:a", f"{audio_kbps}k",
                                    "-ar", "48000",
                                    "-ac", "2",
                                    full_out
                                ]
                        else:
                            cmd = encoder["command"][mode](
                                full_in, full_out, video_kbps,
                                (audio_name, audio_kbps), width, height, gpu_device
                            )

                        self.log(f"▶️ Starting encode: {filename} ({res})")
                        self.log(" ".join(cmd))

                        self.current_input_file = full_in  
                        self.task_start_time = time.time()
                        self.current_process = subprocess.Popen(
                            cmd,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,
                            universal_newlines=True,
                            encoding='utf-8',
                            errors='replace',
                            bufsize=1,
                            creationflags=subprocess.CREATE_NO_WINDOW
                        )
                        self.active_processes.append(self.current_process)

                        # Read output line by line
                        last_update = time.time()  # ADD HEARTBEAT TRACKER
                        for line in self.current_process.stdout:
                            if time.time() - last_update > 120:  # 2 minutes without updates
                                self.log(f"⚠️ No progress updates for 2 minutes - terminating")
                                self.terminate_process_tree(self.current_process)
                                status = "Failed"
                                break
                            last_update = time.time()
                            
                            progress_data = encoder["progress_parser"](line)
                            if progress_data:
                                # Ensure we have required fields
                                percent = progress_data.get('percent', 0)
                                current_fps = progress_data.get('current_fps', 0)
                                avg_fps = progress_data.get('avg_fps', 0)
                                eta = progress_data.get('eta', "00h00m00s")
                                
                                self.update_task_progress(filename, res, percent, current_fps, avg_fps, eta)

                        # Process completed normally
                        try:
                            returncode = self.current_process.wait(timeout=3600)  # 1 hour timeout
                        except subprocess.TimeoutExpired:
                            self.terminate_process_tree(self.current_process)
                            status = "Failed"
                            self.log(f"🕒 Encoding timed out for {filename} ({res})")
                        
                        # Enhanced completion check
                        if returncode != 0 or not self.verify_encode_output(full_out, full_in):  # Added full_in parameter
                            status = "Failed"
                            self.log(f"❌ Encoding failed for {filename} ({res}) - return code {returncode}")
                            if os.path.exists(full_out):
                                try:
                                    os.remove(full_out)
                                except Exception as e:
                                    self.log(f"⚠️ Couldn't delete failed output: {str(e)}")
                        else:
                            status = "Success"

                        # Final progress + wait + thumbnail + cleanup
                        self.current_process.wait()
                        returncode = self.current_process.returncode
                        status = "Success" if (returncode == 0 and self.verify_encode_output(full_out)) else "Failed"
                        self.encode_tracker.mark_encoded(full_in, res)

                        if status == "Success":
                            self.update_task_progress(filename, res, 100.0, 0, 0, "00h00m00s")
                            self.update_queue_item_status(filename, res, status)
                            self.log(f"✅ Encoding completed for {filename} ({res})")
                            
                            # Generate thumbnails first if enabled
                            if self.generate_thumb.get() and not self.audio_only.get():
                                try:
                                    self.generate_thumbnails(full_out, full_out, duration)
                                except Exception as e:
                                    self.log(f"⚠️ Failed to generate thumbnails: {str(e)}")
                                
                            # Then move the completed file if enabled
                            self.file_mover.move_file(full_out, "video")
                            
                            # Move any generated thumbnails
                            if self.generate_thumb.get() and not self.audio_only.get():
                                base_name = os.path.splitext(os.path.basename(full_out))[0]
                                output_dir = self.output_path.get()
                                for i in range(1, self.thumb_count.get() + 1):
                                    thumb_path = os.path.join(output_dir, f"{base_name}_thumb_{i}.jpg")
                                    if os.path.exists(thumb_path):
                                        self.file_mover.move_file(thumb_path, "thumbnail")
                                        
                            if self.auto_delete.get():
                                self.file_cleaner.delete_file(full_in)
                        else:
                            failure_reason = []
                            if returncode != 0:
                                failure_reason.append(f"return code {returncode}")
                            if not os.path.exists(full_out):
                                failure_reason.append("output file missing")
                            self.log(f"❌ Encoding failed for {filename} ({res}): {', '.join(failure_reason)}")

                        self.completed_tasks += 1
                        self.task_queue.task_done()
                        self.update_progress_display()
                        self.show_notification("✅ Encoding Complete", f"{filename} ({res})")

                    except queue.Empty:
                        break
                    except Exception as e:
                        self.log(f"❌ Worker error: {e}")
                        status = "Failed"
                    finally:
                        
                        self.update_queue_item_status(filename, res, status)
                        self.completed_tasks += 1
                        self.update_progress_display()

            except Exception as e:
                self.log(f"❌ Worker thread error: {e}")
                return False
            
    def update_task_progress(self, filename, res, percent, current_fps, avg_fps, eta):
        # Truncate filename if too long, keeping extension
        display_name = filename
        if len(filename) > 30:  # Adjust this number based on your UI width
            name, ext = os.path.splitext(filename)
            display_name = f"{name[:20]}...{ext}"
        
        self.current_task.set(f"Encoding: {display_name} ({res})")
        self.progress_details.set(
            f"Progress: {percent:.1f}% | FPS: {current_fps:.1f} (avg {avg_fps:.1f}) | ETA: {eta}"
        )
        self.progress_value.set(percent)
        self.update_queue_progress(filename, res, percent, eta)
        self.progress_bar["value"] = percent
        self.root.update_idletasks()
        self.root.update()

    def update_progress_display(self):
        if self.total_tasks > 0:
            overall_percent = (self.completed_tasks / self.total_tasks) * 100
            self.progress_value.set(overall_percent)
            self.progress_bar["value"] = overall_percent
            self.root.update_idletasks()

    def log_completion(self, filename, full_out, res, duration, status):
        # Rotate log if needed before writing
        log_path = os.path.join(self.output_path.get(), "encode_log.csv")
        self.ensure_log_rotated()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        with open(log_path, "a", newline="", encoding="utf-8") as log_file:
            writer = csv.writer(log_file)
            if os.path.getsize(log_path) == 0:  # Write header if new file
                writer.writerow(["Filename", "Duration", "Resolution", "File Size MB", "Status", "Timestamp", "Encoder", "Audio Quality", "Encoding Mode", "Threads", "Resolutions"])
            writer.writerow([
                filename,
                round(duration, 1),
                res,
                round(os.path.getsize(full_out) / (1024 * 1024), 2),
                status,
                timestamp,
                self.encoder_name.get(),
                self.audio_quality.get(),
                self.encoding_mode.get(),
                self.thread_count.get(),
                ', '.join([r for r, v in self.res_vars.items() if v.get()])
            ])

    def stop_encoding(self):
        """More thorough encoding stop"""
        self.cancel_flag = True
        self.pause_flag.set()  # Unpause if paused
        
        # Terminate all active processes
        for process in self.active_processes:
            if process and process.poll() is None:
                try:
                    self.terminate_process_tree(process)
                except Exception as e:
                    self.log(f"⚠️ Failed to terminate process: {e}")
        
        # Clear the process list
        self.active_processes.clear()
        
        # Update UI and state
        self.is_encoding = False
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.pause_btn.config(state=tk.DISABLED)
        
        # Update queue items
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item, "values")
            if len(values) >= 3 and values[2] == "Processing":
                self.queue_tree.item(item, values=(values[0], values[1], "Cancelled", "", ""))
        
        self.save_queue_state()
        self.current_task.set("Encoding stopped")
        self.log("⛔ Encoding stopped by user")

        # Force finish encoding state
        self.finish_encoding()
    def finish_encoding(self):
        # Clean up any remaining processes
        if hasattr(self, 'active_processes'):
            self.active_processes.clear()

        # Update any remaining "Processing" items to "Cancelled"
        for item in self.queue_tree.get_children():
            values = self.queue_tree.item(item, "values")
            if len(values) >= 3 and values[2] == "Processing":
                self.queue_tree.item(item, values=(values[0], values[1], "Cancelled", "", ""))

        if self.observer:
            self.observer.stop()
            self.observer = None

        self.is_encoding = False
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        self.pause_btn.config(state=tk.DISABLED)

        end_time = time.time()
        elapsed = end_time - self.start_time if self.start_time else 0
        elapsed_str = time.strftime("%Hh%Mm%Ss", time.gmtime(elapsed))

        # Final summary update
        if self.cancel_flag:
            self.current_task.set(f"Encoding cancelled after {elapsed_str}")
            self.progress_details.set(f"Completed {self.completed_tasks} of {self.total_tasks} tasks")
            self.log(f"Encoding cancelled after {elapsed_str}")
            notification.notify(title="Cancelled", message="Encoding was cancelled.")
            # Only show the message box here, not in cancel_encoding
            messagebox.showinfo("Encoding Cancelled", "Encoding was cancelled by the user.")
        else:
            self.current_task.set(f"Encoding completed in {elapsed_str}")
            self.progress_details.set(f"Successfully processed {self.completed_tasks} tasks")
            self.log(f"Encoding completed in {elapsed_str}")
            notification.notify(title="Done", message="Encoding complete.")
            messagebox.showinfo("Encoding Complete", "All queued files have been processed.")

        # Summary popup - keep this separate from the cancellation notice
        status_counts = {"Success": 0, "Failed": 0, "Skipped": 0, "Cancelled": 0}
        for item in self.queue_tree.get_children():
            status = self.queue_tree.item(item)["values"][2]
            if status in status_counts:
                status_counts[status] += 1

        # Only show summary if we have completed tasks
        if self.completed_tasks > 0:
            messagebox.showinfo("Encoding Summary", (
                f"✅ Success: {status_counts['Success']}\n"
                f"❌ Failed: {status_counts['Failed']}\n"
                f"⏭️ Skipped: {status_counts['Skipped']}\n"
                f"⛔ Cancelled: {status_counts['Cancelled']}\n"
            ))

        if self.observer and self.monitor_folder.get():
            self.start_folder_monitoring()  # Restart monitoring if needed

    def detect_gpus(self):
        """Detect available GPUs with detailed information"""
        gpus = []
        
        try:
            # Try using Windows Management Instrumentation (WMI) for accurate GPU detection
            try:
                import wmi
                c = wmi.WMI()
                for gpu in c.Win32_VideoController():
                    if gpu.Name:  # Skip null/empty entries
                        gpu_info = {
                            'name': gpu.Name.strip(),
                            'vendor': self._infer_gpu_vendor(gpu.Name),
                            'memory': getattr(gpu, 'AdapterRAM', 0),
                            'driver_version': getattr(gpu, 'DriverVersion', 'unknown')
                        }
                        gpus.append(gpu_info)
                return gpus
            except ImportError:
                pass
            
            # Fallback to FFmpeg if WMI not available
            result = subprocess.run(
                [FFMPEG_PATH, "-hide_banner", "-hwaccels"],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW
            )
            
            hwaccels = [line.strip() for line in result.stdout.split('\n') if line.strip()]
            
            # More detailed mapping of hwaccel methods to GPU vendors
            hwaccel_map = {
                'cuda': 'NVIDIA',
                'nvenc': 'NVIDIA',
                'dxva2': 'AMD/Intel',
                'd3d11va': 'AMD/Intel',
                'qsv': 'Intel',
                'opencl': 'AMD/NVIDIA/Intel',
                'vulkan': 'AMD/NVIDIA/Intel'
            }
            
            # Deduplicate while preserving order
            seen = set()
            for method in hwaccels[1:]:  # Skip header line
                vendor = hwaccel_map.get(method.lower(), 'Unknown')
                if vendor not in seen:
                    seen.add(vendor)
                    gpus.append({
                        'name': f"{vendor} GPU ({method})",
                        'vendor': vendor,
                        'memory': 0,
                        'driver_version': 'unknown'
                    })
                    
            return gpus
            
        except Exception as e:
            self.log(f"GPU detection error: {str(e)}")
            return []

    def _infer_gpu_vendor(self, name):
        """Helper to infer GPU vendor from name"""
        name_lower = name.lower()
        if 'nvidia' in name_lower or 'geforce' in name_lower:
            return 'NVIDIA'
        elif 'amd' in name_lower or 'radeon' in name_lower:
            return 'AMD'
        elif 'intel' in name_lower or 'iris' in name_lower or 'uhd' in name_lower:
            return 'Intel'
        return 'Unknown'
        
    def update_gpu_options(self, event=None):
        """Update GPU device selection options based on encoder choice"""
        try:
            selected_encoder = self.encoder_name.get()
            encoder_info = self.ENCODERS.get(selected_encoder, {})
            
            # Clear existing widgets if they exist
            if hasattr(self, 'gpu_device_combo'):
                self.gpu_device_combo.destroy()
            for widget in self.gpu_frame.winfo_children():
                widget.destroy()

            # Only show GPU options for GPU encoders
            if encoder_info.get("type") == "gpu":
                gpus = self.detect_gpus()
                if gpus:
                    # Create label
                    ttk.Label(self.gpu_frame, text="GPU Device:").grid(row=0, column=0, sticky="w")
                    
                    # Create new combo box
                    self.gpu_device = tk.StringVar()
                    self.gpu_device_combo = ttk.Combobox(
                        self.gpu_frame,
                        textvariable=self.gpu_device,
                        width=40,
                        state="readonly"
                    )
                    
                    # Format GPU info for display
                    def format_gpu_info(gpu):
                        memory_gb = round(gpu['memory']/(1024**3)) if gpu['memory'] else "Unknown"
                        return f"{gpu['name']} ({gpu['vendor']}, {memory_gb} GB)"
                    
                    # Set combo box values
                    self.gpu_device_combo['values'] = [
                        f"{i}: {format_gpu_info(gpu)}" for i, gpu in enumerate(gpus)
                    ]
                    self.gpu_device_combo.current(0)
                    self.gpu_device_combo.grid(row=0, column=1, sticky="ew")
                    
                    # Show the frame
                    self.gpu_frame.grid()
                    return
            
            # Hide if not GPU encoder
            self.gpu_frame.grid_remove()
        except Exception as e:
            self.log(f"Error updating GPU options: {str(e)}")

    def create_settings_controls(self, frame):
        """Create scrollable encoding settings controls"""
        # Create main container
        container = ttk.Frame(frame)
        container.pack(fill=tk.BOTH, expand=True)
        
        # Create canvas and scrollbar
        canvas = tk.Canvas(container)
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
        scrollable_frame = ttk.Frame(canvas)
        
        # Configure canvas scrolling
        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        # Pack widgets
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
        # Mousewheel scrolling
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        # Resolution selection
        ttk.Label(scrollable_frame, text="Resolutions:").grid(row=0, column=0, sticky="w")
        res_frame = ttk.Frame(scrollable_frame)
        res_frame.grid(row=1, column=0, columnspan=2, sticky="w")
        
        resolutions = list(self.get_resolution_map().keys())
        for res in resolutions:
            ttk.Checkbutton(res_frame, text=res, variable=self.res_vars[res]).pack(side=tk.LEFT, padx=(0, 2))
        
        # Encoder selection
        ttk.Label(scrollable_frame, text="Encoder:").grid(row=2, column=0, sticky="w", pady=(2, 0))
        self.encoder_combo = ttk.Combobox(
            scrollable_frame, 
            textvariable=self.encoder_name, 
            values=list(self.ENCODERS.keys()),
            state="readonly"
        )
        self.encoder_combo.grid(row=3, column=0, sticky="ew", pady=(0, 2))
        self.encoder_combo.current(0)
        self.encoder_combo.bind("<<ComboboxSelected>>", self.update_gpu_options)
        self.auto_selected_label = ttk.Label(
            scrollable_frame, 
            textvariable=self.auto_selected_label_text, 
            foreground="gray"
        )
        self.auto_selected_label.grid(row=3, column=1, sticky="w")
        
        # Encoding Mode Selection
        ttk.Label(scrollable_frame, text="Encoding Mode:").grid(row=4, column=0, sticky="w")
        mode_menu = ttk.OptionMenu(
            scrollable_frame, 
            self.encoding_mode, 
            "ConstantQuality",
            "ConstantQuality", 
            "TargetSize", 
            "OverallBitrate",
            command=self.toggle_encoding_fields
        )
        mode_menu.grid(row=5, column=0, sticky="ew", pady=(0, 2))
        
        # Mode-specific controls
        self.mode_controls_frame = ttk.Frame(scrollable_frame)
        self.mode_controls_frame.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(0,5))
        
        # CRF Slider
        self.crf_frame = ttk.Frame(self.mode_controls_frame)
        self.crf_label = ttk.Label(self.crf_frame, text="Quality (CRF):")
        self.crf_label.pack(side=tk.LEFT)
        self.crf_slider = ttk.Scale(
            self.crf_frame,
            from_=16,
            to_=28,
            orient="horizontal",
            command=lambda v: self.crf_value_var.set(f"{float(v):.1f}")
        )
        self.crf_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        self.crf_value_var = tk.StringVar(value="23.0")
        self.crf_value_label = ttk.Label(self.crf_frame, textvariable=self.crf_value_var)
        self.crf_value_label.pack(side=tk.LEFT)
        self.crf_slider.set(23)
        
        # Target Size controls
        self.target_size_frame = ttk.Frame(self.mode_controls_frame)
        self.target_size_label = ttk.Label(self.target_size_frame, text="Target Size (MB):")
        self.target_size_label.pack(side=tk.LEFT)
        self.target_size_entry = ttk.Entry(self.target_size_frame, width=8)
        self.target_size_entry.pack(side=tk.LEFT, padx=5)
        
        # Bitrate controls
        self.bitrate_frame = ttk.Frame(self.mode_controls_frame)
        self.bitrate_label = ttk.Label(self.bitrate_frame, text="Overall Bitrate (kbps):")
        self.bitrate_label.pack(side=tk.LEFT)
        self.bitrate_entry = ttk.Entry(self.bitrate_frame, width=8)
        self.bitrate_entry.pack(side=tk.LEFT, padx=5)
        
        # Initialize hidden
        self.crf_frame.pack_forget()
        self.target_size_frame.pack_forget()
        self.bitrate_frame.pack_forget()
        
        # Audio settings
        ttk.Label(scrollable_frame, text="Audio Quality:").grid(row=7, column=0, sticky="w", pady=(2, 0))
        self.audio_combo = ttk.Combobox(
            scrollable_frame,
            textvariable=self.audio_quality,
            values=list(self.get_audio_bitrates().keys()),
            state="readonly"
        )
        self.audio_combo.grid(row=8, column=0, sticky="ew", pady=(0, 2))
        self.audio_combo.current(1)
        
        # Thread count
        ttk.Label(scrollable_frame, text="Thread Count:").grid(row=9, column=0, sticky="w", pady=(2, 0))
        self.thread_spin = ttk.Spinbox(
            scrollable_frame, 
            from_=1, 
            to=8, 
            textvariable=self.thread_count, 
            width=5
        )
        self.thread_spin.grid(row=10, column=0, sticky="w", pady=(0, 2))
        
        # GPU device selection frame
        self.gpu_frame = ttk.Frame(scrollable_frame)
        self.gpu_frame.grid(row=11, column=0, columnspan=2, sticky="ew", pady=(5,0))
        self.gpu_frame.grid_remove()  # Hidden by default

    

    def update_selected_preset(self):
        """Backup and overwrite selected preset with current settings"""
        selected = self.preset_list.selection()
        if not selected:
            messagebox.showwarning("No Selection", "Please select a preset to update.")
            return
        filename = self.preset_list.item(selected[0])['values'][0]
        path = os.path.join(self.preset_dir, filename)

        # Backup existing preset
        try:
            backup_dir = os.path.join(self.preset_dir, "backups")
            os.makedirs(backup_dir, exist_ok=True)
            timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            backup_path = os.path.join(backup_dir, f"{filename.replace('.json', '')}_{timestamp}.json")
            shutil.copyfile(path, backup_path)
            self.log(f"🛡️ Backup saved: {os.path.basename(backup_path)}")
        except Exception as e:
            self.log(f"⚠️ Backup failed: {e}")

    def save_as_new_preset(self):
        """Prompt for a name and save current settings as a new preset"""
        name = simpledialog.askstring("Save As", "Enter preset name (no extension):")
        if not name:
            return
        if not name.endswith(".json"):
            name += ".json"
        path = os.path.join(self.preset_dir, name)

        preset = {
            "input_path": self.input_path.get(),
            "output_path": self.output_path.get(),
            "encoding_mode": self.encoding_mode.get(),
            "audio_quality": self.audio_quality.get(),
            "encoder_name": self.encoder_name.get(),
            "thread_count": self.thread_count.get(),
            "monitor_folder": self.monitor_folder.get(),
            "resolutions": {res: var.get() for res, var in self.res_vars.items()},
            "meta_title": self.meta_title.get(),
            "meta_year": self.meta_year.get(),
            "generate_thumb": self.generate_thumb.get(),
            "audio_only": self.audio_only.get()
        }

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(preset, f, indent=2)
            self.refresh_preset_list()
            self.log(f"💾 Saved new preset: {name}")
        except Exception as e:
            messagebox.showerror("Save Error", f"Failed to save preset: {e}")



    def save_session(self):
        session_data = {
            "input_path": self.input_path.get(),
            "output_path": self.output_path.get(),
            "encoding_mode": self.encoding_mode.get(),
            "audio_quality": self.audio_quality.get(),
            "encoder_name": self.encoder_name.get(),
            "thread_count": self.thread_count.get(),
            "monitor_folder": self.monitor_folder.get(),
            "resolutions": {res: var.get() for res, var in self.res_vars.items()},
            "meta_title": self.meta_title.get(),
            "meta_year": self.meta_year.get(),
            "generate_thumb": self.generate_thumb.get(),
            "audio_only": self.audio_only.get()
        }
        try:
            with open(self.SESSION_FILE, "w", encoding="utf-8") as f:
                json.dump(session_data, f, indent=2)
            self.log(f"💾 Session saved to {self.SESSION_FILE}")
        except Exception as e:
            self.log(f"⚠️ Failed to save session: {e}")


    def load_session(self):
        if not os.path.exists(self.SESSION_FILE):
            return
            
        try:
            with open(self.SESSION_FILE, "r", encoding="utf-8") as f:
                session_data = json.load(f)
                
            # Load all settings
            self.input_path.set(session_data.get("input_path", ""))
            self.output_path.set(session_data.get("output_path", ""))
            self.encoding_mode.set(session_data.get("encoding_mode", "TargetSize"))
            self.audio_quality.set(session_data.get("audio_quality", "AAC 128k (Stereo)"))
            self.encoder_name.set(session_data.get("encoder_name", list(self.ENCODERS.keys())[0]))
            self.thread_count.set(session_data.get("thread_count", 2))
            self.monitor_folder.set(session_data.get("monitor_folder", False))
            self.meta_title.set(session_data.get("meta_title", ""))
            self.meta_year.set(session_data.get("meta_year", ""))
            self.generate_thumb.set(session_data.get("generate_thumb", True))
            self.audio_only.set(session_data.get("audio_only", False))
            
            # Load resolutions
            for res, val in session_data.get("resolutions", {}).items():
                if res in self.res_vars:
                    self.res_vars[res].set(val)
            
            # Auto-start monitoring if enabled
            if self.input_path.get():
                self.monitor_folder.set(True)
                self.start_folder_monitoring()
                
            self.log("📂 Reloaded last session.")
        except Exception as e:
            self.log(f"⚠️ Failed to load session: {e}")

    def on_close(self):
        """Clean up before closing"""
        if hasattr(self, 'monitor'):
            self.monitor.stop()
        self.save_session()
        self.root.destroy()
        
    def create_thumbnail_tab(self, tab):
        """Create thumbnail generation tab with consistent styling"""
        main_frame = ttk.Frame(tab, padding=10)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Section 1: Automatic Thumbnail Generation
        auto_frame = ttk.LabelFrame(main_frame, text="Automatic Thumbnails", padding=10)
        auto_frame.pack(fill=tk.X, pady=(0, 10))
        
        # Enable checkbox
        ttk.Checkbutton(auto_frame, text="Generate Thumbnails", variable=self.generate_thumb).pack(anchor=tk.W)
        
        # Thumbnail count controls
        count_frame = ttk.Frame(auto_frame)
        count_frame.pack(anchor=tk.W, pady=(10, 0))
        ttk.Label(count_frame, text="Number of Thumbnails:").pack(side=tk.LEFT)
        ttk.Spinbox(count_frame, from_=1, to=10, textvariable=self.thumb_count, width=5).pack(side=tk.LEFT, padx=5)
        
        # Open folder button
        ttk.Button(auto_frame, text="📂 Open Output Folder", command=self.open_output_folder).pack(anchor=tk.W, pady=(15, 5))

        # Section 2: Manual Thumbnail Generator
        manual_frame = ttk.LabelFrame(main_frame, text="Manual Thumbnail Generator", padding=10)
        manual_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        
        # Initialize variables if they don't exist
        if not hasattr(self, 'save_comparison'):
            self.save_comparison = tk.BooleanVar(value=True)
        
        # File selection controls
        def create_file_selector(parent, label_text, var):
            frame = ttk.Frame(parent)
            frame.pack(fill=tk.X, pady=(0, 10))
            
            ttk.Label(frame, text=label_text).pack(side=tk.LEFT, padx=(0, 10))
            entry = ttk.Entry(frame, textvariable=var, width=60)
            entry.pack(side=tk.LEFT, expand=True, fill=tk.X)
            
            browse_btn = ttk.Button(frame, text="Browse", 
                                  command=lambda: self.browse_file(var))
            browse_btn.pack(side=tk.LEFT, padx=(5, 0))
            return entry

        # Create file selectors
        self.thumb_source_path = tk.StringVar()
        self.thumb_encoded_path = tk.StringVar()
        self.thumb_timestamps = tk.StringVar(value="00:01:00,00:03:00,00:05:00")
        self.thumb_output_format = tk.StringVar(value="jpg")
        self.thumb_generate_only = tk.BooleanVar(value=False)

        create_file_selector(manual_frame, "Source File:", self.thumb_source_path)
        create_file_selector(manual_frame, "Encoded File:", self.thumb_encoded_path)

        # Timestamp controls
        ts_frame = ttk.Frame(manual_frame)
        ts_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(ts_frame, text="Timestamps (comma-separated):").pack(side=tk.LEFT, padx=(0, 10))
        ts_entry = ttk.Entry(ts_frame, textvariable=self.thumb_timestamps, width=40)
        ts_entry.pack(side=tk.LEFT, expand=True, fill=tk.X)

        # Format selection
        format_frame = ttk.Frame(manual_frame)
        format_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(format_frame, text="Output Format:").pack(side=tk.LEFT, padx=(0, 10))
        ttk.Combobox(format_frame, textvariable=self.thumb_output_format, 
                    values=["jpg", "png", "webp"], width=7).pack(side=tk.LEFT)

        # Checkboxes
        ttk.Checkbutton(manual_frame, text="Generate Thumbnail Only (no comparison)", 
                       variable=self.thumb_generate_only).pack(anchor=tk.W, pady=(5, 0))
        ttk.Checkbutton(manual_frame, text="Save Comparison Image", 
                       variable=self.save_comparison).pack(anchor=tk.W)

        # Generate button
        btn_frame = ttk.Frame(manual_frame)
        btn_frame.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(btn_frame, text="Generate + Compare", 
                  command=self.generate_manual_thumbnails).pack()

    def browse_file(self, var):
        """File browser for thumbnail generation"""
        path = filedialog.askopenfilename()
        if path:
            var.set(path)

    def generate_manual_thumbnails(self):
        """Handle manual thumbnail generation"""
        # Use the encoded file path if available, otherwise use source file
        input_file = self.thumb_encoded_path.get().strip() or self.thumb_source_path.get().strip()
        ts_list = [t.strip() for t in self.thumb_timestamps.get().split(",") if t.strip()]
        ext = self.thumb_output_format.get().lower()
        
        if not input_file or not ts_list:
            self.log("❌ Please provide a file and timestamps")
            return

        base_name = os.path.splitext(os.path.basename(input_file))[0]
        out_dir = self.output_path.get()

        for i, ts in enumerate(ts_list, 1):
            out_path = os.path.join(out_dir, f"{base_name}_manual_thumb_{i}.{ext}")
            result = generate_single_thumbnail(input_file, ts, out_path, logger=self.log)
            if result:
                self.log(f"✅ Thumbnail {i} created at {ts} -> {out_path}")
                if not self.thumb_generate_only.get() and self.thumb_source_path.get().strip():
                    show_comparison_popup_batch(
                        self.thumb_source_path.get(), out_path, ts,
                        save=self.save_comparison.get(), out_dir=out_dir, index=i,
                        base_name=base_name, logger=self.log
                    )

    def open_output_folder(self):
        """Open output folder in system file explorer"""
        folder = self.output_path.get()
        if os.path.isdir(folder):
            os.startfile(folder)
        else:
            messagebox.showerror("Folder Error", "Output folder is not set or does not exist.")
        
    def create_header(self):
        """Create the header section with title and quick actions"""
        header = ttk.Frame(self.root, padding=10)
        header.grid(row=0, column=0, sticky="ew")
        
        # Title and version
        ttk.Label(header, text="mRs Video Encoder Pro", 
                 font=('Helvetica', 16, 'bold')).pack(side=tk.LEFT)
        
        # Quick action buttons
        action_frame = ttk.Frame(header)
        action_frame.pack(side=tk.RIGHT)
        
        ttk.Button(action_frame, text="⚙️ Last Preset", style=SECONDARY, command=self.load_preset).pack(side=tk.LEFT, padx=5)
        ttk.Button(action_frame, text="ℹ️ Help", style=SECONDARY, command=self.open_help_popup).pack(side=tk.LEFT, padx=5)
        
    def create_main_panels(self):
        """Create the main content panels"""
        main_container = ttk.Frame(self.root)
        main_container.grid(row=1, column=0, sticky="nsew", padx=10, pady=5)
        main_container.grid_columnconfigure(0, weight=1)
        main_container.grid_rowconfigure(0, weight=1)
        
        # Create notebook for tabbed interface
        notebook = ttk.Notebook(main_container)
        
        
        
        notebook.grid(row=0, column=0, sticky="nsew")
        
        # Add tabs
        self.create_encoding_tab(notebook)
        self.create_presets_tab(notebook)
        self.create_queue_tab(notebook)
        self.create_logs_tab(notebook)
        
    def create_encoding_tab(self, notebook):
        """Create the main encoding tab"""
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="Encoding")
        
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(1, weight=1)  # Content area should expand
        
        # Input/Output section
        io_frame = ttk.LabelFrame(tab, text="Input/Output", padding=10)
        io_frame.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 10))
        
        # Settings panel (left)
        settings_frame = ttk.LabelFrame(tab, text="Encoding Settings", padding=10)
        settings_frame.grid(row=1, column=0, sticky="nsew", padx=(0, 5))
        
        # Preview/Progress panel (right)
        progress_frame = ttk.LabelFrame(tab, text="Encoding Progress", padding=10)
        progress_frame.grid(row=1, column=1, sticky="nsew", padx=(5, 0))
        
        self.create_io_controls(io_frame)
        self.create_settings_controls(settings_frame)
        self.create_progress_controls(progress_frame)
        
    def create_io_controls(self, frame):
        """Create input/output controls using grid layout"""
        # Configure grid weights for the frame (4 columns total)
        frame.columnconfigure(0, weight=1)  # Left column (input/output)
        frame.columnconfigure(1, weight=0)  # Middle-left (empty)
        frame.columnconfigure(2, weight=1)  # Middle-right (rename pattern)
        frame.columnconfigure(3, weight=1)  # Right column (metadata)

        # Set fixed width for entry boxes
        entry_width = 30  # Adjust this value to make boxes shorter/longer
        
        # Row 0: Source Folder (left) and Metadata (right)
        ttk.Label(frame, text="Source Folder:").grid(row=0, column=0, sticky="w")
        
        # Source entry with browse button
        entry_frame = ttk.Frame(frame)
        entry_frame.grid(row=1, column=0, sticky="w")
        self.input_entry = ttk.Entry(entry_frame, textvariable=self.input_path, width=entry_width)
        self.input_entry.pack(side=tk.LEFT, padx=(0,5))
        ttk.Button(entry_frame, text="Browse...", style=SECONDARY, 
                  command=self.browse_input).pack(side=tk.LEFT)
        
        # Rename Pattern (centered)
        ttk.Label(frame, text="Rename Pattern:").grid(row=0, column=2, sticky="w", padx=(20,0))
        self.rename_entry = ttk.Entry(frame, textvariable=self.rename_pattern, width=20)
        self.rename_entry.grid(row=1, column=2, sticky="w", padx=(20,0))
        
        # Branding Tag (under Rename Pattern)
        ttk.Label(frame, text="Branding Tag:").grid(row=2, column=2, sticky="w", padx=(20,0))
        branding_entry = ttk.Entry(frame, textvariable=self.branding_tag, width=20)
        branding_entry.grid(row=3, column=2, sticky="w", padx=(20,0))
        
        # Metadata section (right side)
        meta_frame = ttk.LabelFrame(frame, text="Metadata", padding=(10,5))
        meta_frame.grid(row=0, column=3, rowspan=4, sticky="nsew", padx=(20,0), pady=(0,0))
        
        ttk.Label(meta_frame, text="Title:").grid(row=0, column=0, sticky="e", padx=(0,5))
        ttk.Entry(meta_frame, textvariable=self.meta_title, width=20).grid(row=0, column=1, sticky="w")
        
        ttk.Label(meta_frame, text="Year:").grid(row=1, column=0, sticky="e", padx=(0,5), pady=(5,0))
        ttk.Entry(meta_frame, textvariable=self.meta_year, width=8).grid(row=1, column=1, sticky="w", pady=(5,0))
        
        # Row 2: Destination Folder (left)
        ttk.Label(frame, text="Destination Folder:").grid(row=2, column=0, sticky="w", pady=(10,0))
        
        # Destination entry with browse button
        dest_frame = ttk.Frame(frame)
        dest_frame.grid(row=3, column=0, sticky="w")
        self.output_entry = ttk.Entry(dest_frame, textvariable=self.output_path, width=entry_width)
        self.output_entry.pack(side=tk.LEFT, padx=(0,5))
        ttk.Button(dest_frame, text="Browse...", style=SECONDARY, 
                  command=self.browse_output).pack(side=tk.LEFT)
        
        # Row 4: Checkboxes (span all columns)
        options_frame = ttk.Frame(frame)
        options_frame.grid(row=4, column=0, columnspan=4, sticky="w", pady=(10,0))
        
        ttk.Checkbutton(options_frame, text="Monitor folder", 
                       variable=self.monitor_folder).pack(side=tk.LEFT, padx=(0, 15))
        ttk.Checkbutton(options_frame, text="Generate thumbnail", 
                       variable=self.generate_thumb).pack(side=tk.LEFT, padx=(0, 15))
        ttk.Checkbutton(options_frame, text="Audio only mode", 
                       variable=self.audio_only).pack(side=tk.LEFT)
        
        # Row 5: Source Deletion Controls (span all columns)
        del_frame = ttk.Frame(frame)
        del_frame.grid(row=5, column=0, columnspan=4, sticky="w", pady=(10,0))
        
        # Delete source checkbox
        ttk.Checkbutton(
            del_frame,
            text="Delete source after encode",
            variable=self.auto_delete,
            command=self.toggle_auto_delete
        ).pack(side=tk.LEFT, padx=(0,15))
        
        # Deletion mode radio buttons
        mode_frame = ttk.Frame(del_frame)
        mode_frame.pack(side=tk.LEFT)
        ttk.Radiobutton(
            mode_frame,
            text="Recycle Bin",
            variable=self.delete_mode,
            value="recycle",
            command=self.toggle_delete_mode
        ).pack(side=tk.LEFT, padx=(0,10))
        ttk.Radiobutton(
            mode_frame,
            text="Permanent",
            variable=self.delete_mode,
            value="permanent",
            command=self.toggle_delete_mode
        ).pack(side=tk.LEFT)
        # Row 6: File Organization Frame (span all columns) - COMPACT VERSION
        mover_frame = ttk.LabelFrame(frame, text="File Organization", padding=(5, 5))
        mover_frame.grid(row=6, column=0, columnspan=4, sticky="ew", pady=(5, 0))

        # Configure column weights for resizing
        mover_frame.columnconfigure(1, weight=1)  # Make entry fields expandable

        # Completed files settings
        ttk.Checkbutton(
            mover_frame,
            text="Move completed encodes",
            variable=self.file_mover.move_completed
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 2))

        # Entry for completed files path
        ttk.Label(mover_frame, text="Completed:").grid(row=1, column=0, sticky="e", padx=(0, 2))
        self.file_mover.completed_entry = ttk.Entry(mover_frame, width=25)  # Adjust width here (e.g., 25 for longer, 15 for shorter)
        self.file_mover.completed_entry.grid(row=1, column=1, sticky="ew", padx=(0, 2))
        ttk.Button(
            mover_frame,
            text="...",
            width=3,
            command=lambda: self.file_mover._browse_folder(self.file_mover.completed_entry)
        ).grid(row=1, column=2, sticky="w")

        # Thumbnails settings
        ttk.Checkbutton(
            mover_frame,
            text="Move thumbnails",
            variable=self.file_mover.move_thumbnails
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(2, 2))

        # Entry for thumbnails path
        ttk.Label(mover_frame, text="Thumbs:").grid(row=3, column=0, sticky="e", padx=(0, 2))
        self.file_mover.thumbs_entry = ttk.Entry(mover_frame, width=25)  # Adjust width here
        self.file_mover.thumbs_entry.grid(row=3, column=1, sticky="ew", padx=(0, 2))
        ttk.Button(
            mover_frame,
            text="...",
            width=3,
            command=lambda: self.file_mover._browse_folder(self.file_mover.thumbs_entry)
        ).grid(row=3, column=2, sticky="w")

        # Load any saved settings
        self.file_mover._load_settings()

        
    def create_progress_controls(self, frame):
        """Create progress monitoring controls"""
        # Progress bar
        self.progress_bar = ttk.Progressbar(frame, variable=self.progress_value, style=SUCCESS)
        self.progress_bar.pack(fill=tk.X, pady=(0, 10))
        
        # Progress info
        info_frame = ttk.Frame(frame)
        info_frame.pack(fill=tk.X)
        
        ttk.Label(info_frame, text="Current File:").pack(side=tk.LEFT)
        self.current_file = ttk.Label(info_frame, textvariable=self.current_task, font=('TkDefaultFont', 9))
        self.current_file.pack(side=tk.LEFT, padx=(5, 0))
        
        ttk.Label(info_frame, text="Status:").pack(side=tk.LEFT, padx=(10, 0))
        self.status_label = ttk.Label(info_frame, textvariable=self.progress_details, font=('TkDefaultFont', 9))
        self.status_label.pack(side=tk.LEFT, padx=(5, 0))
        
        # Task list
        drag_frame = ttk.LabelFrame(frame, text="🎯 Drop Files Here for Encoding")
        drag_frame.pack(fill="both", expand=True, padx=10, pady=10)

        self.drop_text = tk.StringVar(value="⬇️ Drop your .mp4, .mkv, .avi files here ⬇️")

        drop_label = tk.Label(
            drag_frame,
            textvariable=self.drop_text,
            font=("Segoe UI", 12),
            fg="white",
            bg="#2c3e50",
            relief="ridge",
            height=8,
            anchor="center"
        )
        drop_label.pack(fill="both", expand=True)
        drop_label.drop_target_register(DND_FILES)
        drop_label.dnd_bind('<<Drop>>', self.on_file_drop)
    
        # Drag-and-drop label above the queue
        dnd_label = tk.Label(frame, text="", bg="#2e2e2e", height=1)
        dnd_label.pack(fill="x", pady=(10, 0))
        dnd_label.drop_target_register(DND_FILES)
        dnd_label.dnd_bind('<<Drop>>', self.on_file_drop)
        
    def create_presets_tab(self, notebook):
        """Create the presets management tab"""
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="Presets")
        
        # Preset management controls
        ttk.Label(tab, text="Preset Management", font=('Helvetica', 12)).pack(pady=(0, 10))
        
        # Preset list
        preset_frame = ttk.Frame(tab)
        preset_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        
        self.preview_label = ttk.Label(tab, text="Select a preset to preview its settings", anchor="w", justify="left")
        self.preview_label.pack(fill=tk.X, pady=(5, 10))
        self.preset_list = ttk.Treeview(preset_frame, columns=("name", "date"), show="headings", height=8)
        self.preset_list.heading("name", text="Preset Name")
        self.preset_list.heading("date", text="Modified")
        self.preset_list.column("name", width=300)
        self.preset_list.column("date", width=150)
        self.preset_list.pack(fill=tk.BOTH, expand=True)
        self.preset_list.bind("<<TreeviewSelect>>", self.show_preset_preview)
        self.preset_list.heading("name", text="Preset Name")
        self.preset_list.heading("date", text="Last Modified")
        self.preset_list.column("name", width=200)
        self.preset_list.column("date", width=150)
        self.preset_list.pack(fill=tk.BOTH, expand=True)
        
        # Action buttons
        self.refresh_preset_list()
        btn_frame = ttk.Frame(tab)
        btn_frame.pack(fill=tk.X, pady=10)
        
        ttk.Button(btn_frame, text="Save Current Settings", command=self.save_preset).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Load Selected Preset", command=self.load_selected_preset).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Delete Selected Preset", command=self.delete_selected_preset).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Rename Preset", command=self.rename_selected_preset).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="Duplicate Preset", command=self.duplicate_selected_preset).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="💾 Update Selected", style=SUCCESS, command=self.update_selected_preset).pack(pady=3)
        ttk.Button(btn_frame, text="➕ Save As New", style=SECONDARY, command=self.save_as_new_preset).pack(pady=3)
        
        
    def create_queue_tab(self, notebook):
        """Create the queue management tab"""
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="Queue")
        thumb_tab = ttk.Frame(notebook, padding=10)
        notebook.add(thumb_tab, text="🖼 Thumbnails")
        self.create_thumbnail_tab(thumb_tab)
        
        # Label
        ttk.Label(tab, text="Active Task Queue", font=('Helvetica', 12)).pack(pady=(0, 10))

        # Treeview for queue
        columns = ("file", "resolution", "status", "progress", "eta")
        self.queue_tree = ttk.Treeview(tab, columns=columns, show="headings", height=12)
        self.queue_tree.heading("file", text="File")
        self.queue_tree.heading("resolution", text="Resolution")
        self.queue_tree.heading("status", text="Status")
        self.queue_tree.heading("progress", text="Progress")
        self.queue_tree.heading("eta", text="ETA")
        self.queue_tree.column("file", width=400)
        self.queue_tree.column("resolution", width=100)
        self.queue_tree.column("status", width=100)
        self.queue_tree.pack(fill=tk.BOTH, expand=True)

        # Control Buttons
        control_frame = ttk.Frame(tab)
        control_frame.pack(pady=10)

        ttk.Button(control_frame, text="❌ Cancel Selected Task", command=self.cancel_selected_task).pack(side=tk.LEFT, padx=5)
        ttk.Button(control_frame, text="🔁 Retry Failed Task", command=self.retry_failed_task).pack(side=tk.LEFT, padx=5)
        ttk.Button(control_frame, text="🧹 Clear Completed", command=self.clear_completed_tasks).pack(side=tk.LEFT, padx=5)
        ttk.Button(control_frame, text="🗑️ Clear All Queue", style=SECONDARY, command=self.clear_all_tasks).pack(side=tk.LEFT, padx=5)
        
    def create_logs_tab(self, notebook):
        """Create the logs viewing tab"""
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="Logs")
        
        # Log viewer
        log_frame = ttk.Frame(tab)
        log_frame.pack(fill=tk.BOTH, expand=True)
        
        self.log_text = tk.Text(log_frame, wrap=tk.WORD, font=('Consolas', 10))
        scrollbar = ttk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # Add sample log
        self.log_text.insert(tk.END, "Log initialized...\n")
        self.log_text.configure(state=tk.DISABLED)
        

    
    def check_dependencies(self):
        root_dir = os.path.dirname(os.path.abspath(__file__))

        self.handbrake_path = os.path.join(root_dir, "HandBrakeCLI.exe")
        self.ffmpeg_path = os.path.join(root_dir, "ffmpeg.exe")
        self.icon_path = os.path.join(root_dir, "icon.ico")

        errors = []

        if not os.path.exists(self.handbrake_path):
            errors.append("❌ HandBrakeCLI.exe not found in the app root directory.")
            try:
                self.start_btn.config(state=tk.DISABLED)
            except:
                pass

        if not os.path.exists(self.ffmpeg_path):
            self.log("⚠️ ffmpeg.exe not found. Thumbnail generation may be disabled.")

        if not os.path.exists(self.icon_path):
            self.log("⚠️ icon.ico not found. Default window icon will be used.")
        else:
            try:
                self.root.iconbitmap(self.icon_path)
            except Exception as e:
                self.log(f"⚠️ Failed to set window icon: {e}")

        for err in errors:
            self.log(err)
        if errors:
            messagebox.showerror("Missing Dependencies", "\n".join(errors))


        # HandBrakeCLI
        if not os.path.exists(self.handbrake_path):
            hb_path = shutil.which("HandBrakeCLI")
            if hb_path:
                self.handbrake_path = hb_path
                self.log("✅ Found HandBrakeCLI in system PATH.")
            else:
                errors.append("❌ HandBrakeCLI not found.")
                try:
                    self.start_btn.config(state=tk.DISABLED)
                except:
                    pass
                if messagebox.askyesno("Download HandBrakeCLI", "HandBrakeCLI was not found. Download it now?"):
                    webbrowser.open("https://handbrake.fr/downloads2.php")

        # FFmpeg
        if not os.path.exists(self.ffmpeg_path):
            ffmpeg_path = shutil.which("ffmpeg")
            if ffmpeg_path:
                self.ffmpeg_path = ffmpeg_path
                self.log("✅ Found ffmpeg in system PATH.")
            else:
                self.log("⚠️ ffmpeg not found. Thumbnail generation may be disabled.")
                if messagebox.askyesno("Download FFmpeg", "ffmpeg.exe was not found in app root directory. Download it now?"):
                    webbrowser.open("https://ffmpeg.org/download.html")


    def toggle_encoding_fields(self, mode=None):
        """Show/hide appropriate encoding controls based on selected mode"""
        if mode is None:
            mode = self.encoding_mode.get()
        
        # Hide all controls first
        self.crf_frame.pack_forget()
        self.target_size_frame.pack_forget()
        self.bitrate_frame.pack_forget()

        # Show controls based on mode
        if mode == "ConstantQuality":
            self.crf_frame.pack(fill=tk.X, pady=(0,5))
        elif mode == "TargetSize":
            self.target_size_frame.pack(fill=tk.X, pady=(0,5))
        elif mode == "OverallBitrate":
            self.bitrate_frame.pack(fill=tk.X, pady=(0,5))


    def create_footer(self):
        """Create the footer with action buttons"""
        footer = ttk.Frame(self.root, padding=10)
        footer.grid(row=2, column=0, sticky="ew")
        
        # Left side buttons
        left_frame = ttk.Frame(footer)
        left_frame.pack(side=tk.LEFT)
        
        self.start_btn = ttk.Button(left_frame, text="▶ Start Encoding", style=SUCCESS, command=self.start_encoding)
        self.start_btn.pack(side=tk.LEFT, padx=(0, 5))
        
        self.pause_btn = ttk.Button(left_frame, text="⏸ Pause", command=self.toggle_pause, state=tk.DISABLED)
        self.pause_btn.pack(side=tk.LEFT, padx=(0, 5))
        
        self.stop_btn = ttk.Button(left_frame, text="⏹ Stop", command=self.stop_encoding, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT)
        self.check_dependencies()
        
        # Right side buttons
        right_frame = ttk.Frame(footer)
        right_frame.pack(side=tk.RIGHT)
        
        ttk.Button(right_frame, text="🔄 Refresh").pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(right_frame, text="✖ Close", command=self.root.quit).pack(side=tk.LEFT)


    def toggle_auto_delete(self):
        """Handle enabling/disabling of auto-delete with confirmation"""
        if self.auto_delete.get():
            if not self.file_cleaner.show_first_time_warning(self.root):
                self.auto_delete.set(False)
                return
        self.file_cleaner.enabled = self.auto_delete.get()
        mode = "ON" if self.auto_delete.get() else "OFF"
        self.log(f"🗑️ Source file deletion {mode} (Mode: {'Recycle Bin' if self.delete_mode.get() == 'recycle' else 'Permanent'})")
    
    def on_file_drop(self, event):
        dropped_files = self.root.tk.splitlist(event.data)
        for file in dropped_files:
            if file.lower().endswith((".mp4", ".mkv", ".avi", ".mov")):
                try:
                    # Verify the file exists and is accessible
                    if not os.path.exists(file):
                        self.log(f"⚠️ File not found: {file}")
                        self.drop_text.set("⚠️ File not accessible")
                        continue
                    
                    # Check if file is readable
                    try:
                        with open(file, 'rb') as f:
                            if f.read(1) == b'':
                                self.log(f"⚠️ Empty file detected: {file}")
                                self.drop_text.set("⚠️ Empty file detected")
                                continue
                    except IOError as e:
                        self.log(f"⚠️ File access error: {file} - {str(e)}")
                        self.drop_text.set("⚠️ File access error")
                        continue
                    
                    # Add to queue directly (without copying to input directory)
                    threading.Thread(target=self.safe_add_file, args=(file,), daemon=True).start()
                    self.drop_text.set("✅ File added to queue!")
                    
                except Exception as e:
                    self.log(f"❌ Error handling dropped file: {e}")
                    self.drop_text.set("⚠️ Error processing file")
            else:
                self.drop_text.set("⚠️ Unsupported file type")

if __name__ == "__main__":
    root = TkinterDnD.Tk()
    app = EncoderGUI(root)
    root.mainloop()