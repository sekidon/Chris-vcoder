# folder_monitor.py
import os
import time
import logging
import shutil
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

class VideoFileHandler(FileSystemEventHandler):
    def __init__(self, callback, debounce_interval=15):
        super().__init__()
        self.callback = callback
        self.debounce_interval = debounce_interval
        self.last_seen = {}
        self.initial_scan_complete = False
        self.existing_files = set()

    def mark_initial_scan_complete(self):
        """Mark initial scan as complete after a short delay"""
        time.sleep(3)
        self.initial_scan_complete = True
        logging.info("Initial scan complete - now monitoring for new files")

    def record_existing_files(self, folder):
        """Record existing files to ignore them during initial scan"""
        if os.path.isdir(folder):
            self.existing_files = set(
                os.path.join(folder, f)
                for f in os.listdir(folder)
                if f.lower().endswith(('.mp4', '.mkv', '.mov', '.avi'))
            )
            logging.info(f"Recorded {len(self.existing_files)} existing files")

    def on_created(self, event):
        """Handle file creation events"""
        if not event.is_directory and event.src_path.lower().endswith(('.mp4', '.mkv', '.mov', '.avi')):
            filepath = event.src_path
            current_time = time.time()

            if not self.initial_scan_complete:
                logging.debug(f"Ignoring file during initial scan: {filepath}")
                return

            if filepath in self.existing_files:
                logging.debug(f"Ignoring pre-existing file: {filepath}")
                return

            try:
                size = os.path.getsize(filepath) if os.path.exists(filepath) else 0
            except OSError:
                logging.warning(f"Could not access file: {filepath}")
                return

            last_time, last_size = self.last_seen.get(filepath, (0, -1))
            if current_time - last_time < self.debounce_interval and size == last_size:
                logging.debug(f"Ignoring duplicate event for: {filepath}")
                return

            time.sleep(1)
            try:
                new_size = os.path.getsize(filepath) if os.path.exists(filepath) else 0
                if new_size != size or new_size == 0:
                    logging.debug(f"File still changing, ignoring: {filepath}")
                    return
            except OSError:
                return

            self.last_seen[filepath] = (current_time, new_size)
            logging.info(f"New file detected: {filepath}")
            self.callback(filepath)

class FolderMonitor:
    def __init__(self, app, folder=None):
        self.app = app
        self.folder = folder
        self.observer = None
        self.event_handler = None
        self.running = False
        logging.basicConfig(level=logging.INFO)

    def start(self, folder_path):
        """Start monitoring a folder"""
        if not os.path.isdir(folder_path):
            self.app.log(f"⚠️ Monitoring path does not exist: {folder_path}")
            return False

        self.stop()

        try:
            self.event_handler = VideoFileHandler(self.app.safe_add_file)
            self.observer = Observer()
            self.observer.schedule(self.event_handler, folder_path, recursive=False)
            
            self.event_handler.record_existing_files(folder_path)
            
            self.observer.start()
            self.running = True
            self.folder = folder_path
            
            import threading
            threading.Thread(
                target=self.event_handler.mark_initial_scan_complete,
                daemon=True
            ).start()
            
            self.app.log(f"🔍 Started monitoring: {folder_path}")
            return True
        except Exception as e:
            self.app.log(f"❌ Failed to start monitoring: {str(e)}")
            return False

    def stop(self):
        """Stop monitoring"""
        if self.observer:
            try:
                self.observer.stop()
                self.observer.join(timeout=5)
                self.running = False
                self.app.log("⏹ Stopped folder monitoring")
            except Exception as e:
                self.app.log(f"⚠️ Error stopping monitor: {str(e)}")
            finally:
                self.observer = None
                self.folder = None
                self.event_handler = None

    def is_running(self):
        """Check if monitoring is active"""
        return self.running and self.observer and self.observer.is_alive()

    def restart(self, folder_path):
        """Restart monitoring with new path"""
        self.stop()
        return self.start(folder_path)

    def safe_copy(self, src, dst):
        """Safely copy a file with error handling"""
        try:
            shutil.copy2(src, dst)
            self.app.log(f"✅ Copied {os.path.basename(src)} to {dst}")
            return True
        except PermissionError:
            self.app.log(f"🔒 Permission denied copying {src}")
            return False
        except Exception as e:
            self.app.log(f"❌ Copy failed: {str(e)}")
            return False

    def safe_add_file(self, filepath):
        """Safely add a file to the processing queue"""
        try:
            filepath = os.path.abspath(filepath)
            if not os.access(filepath, os.R_OK):
                self.app.log(f"🔒 Source file not readable: {filepath}")
                return False
                
            if not hasattr(self.app, 'input_path'):
                self.app.log("⚠️ App missing input_path attribute")
                return False
                
            return self.app.safe_add_file(filepath)
        except Exception as e:
            self.app.log(f"⚠️ Error adding file: {str(e)}")
            return False