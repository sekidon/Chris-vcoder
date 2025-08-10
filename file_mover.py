# file_mover.py
import os
import shutil
import json
import tkinter as tk
from tkinter import ttk
from typing import Optional
import time  # Added import for time.sleep

class FileMover:
    def __init__(self, logger=None):
        self.logger = logger
        self.enabled = False
        self.completed_folder = ""
        self.thumbnails_folder = ""
        self.move_completed = tk.BooleanVar(value=True)
        self.move_thumbnails = tk.BooleanVar(value=True)
        self.completed_entry = None
        self.thumbs_entry = None
        
    def _log(self, message: str):
        if self.logger:
            self.logger(message)
            
    def set_destinations(self, completed: str, thumbnails: str):
        """Set destination folders with validation"""
        self.completed_folder = completed if os.path.isdir(completed) else ""
        self.thumbnails_folder = thumbnails if os.path.isdir(thumbnails) else ""
        self.enabled = bool(self.completed_folder or self.thumbnails_folder)
        
    def move_file(self, src_path: str, file_type: str = "video") -> bool:
        """
        Move a file to the appropriate destination folder based on its type.
        Includes a 5-second delay before moving to prevent race conditions.
        """
        if not self.enabled or not os.path.exists(src_path):
            return True
            
        try:
            # Add 5-second delay before moving files
            time.sleep(5)
            
            if file_type == "video" and self.move_completed.get() and self.completed_folder:
                dest = os.path.join(self.completed_folder, os.path.basename(src_path))
                if os.path.exists(dest):
                    self._log(f"⚠️ Destination file exists, skipping: {dest}")
                    return False
                if not os.path.exists(src_path):
                    self._log(f"⚠️ Source file disappeared before moving: {src_path}")
                    return False
                shutil.move(src_path, dest)
                self._log(f"📦 Moved completed file to: {dest}")
                return True
                
            elif file_type == "thumbnail" and self.move_thumbnails.get() and self.thumbnails_folder:
                dest = os.path.join(self.thumbnails_folder, os.path.basename(src_path))
                if os.path.exists(dest):
                    self._log(f"⚠️ Destination thumbnail exists, skipping: {dest}")
                    return False
                if not os.path.exists(src_path):
                    self._log(f"⚠️ Thumbnail file disappeared before moving: {src_path}")
                    return False
                shutil.move(src_path, dest)
                self._log(f"🖼️ Moved thumbnail to: {dest}")
                return True
                
            return True
            
        except Exception as e:
            self._log(f"❌ Failed to move {file_type} file: {str(e)}")
            return False

    def _browse_folder(self, entry_widget: ttk.Entry):
        """Open folder browser and update entry widget"""
        folder = tk.filedialog.askdirectory()
        if folder:
            entry_widget.delete(0, tk.END)
            entry_widget.insert(0, folder)
            self.save_settings()
            
    def save_settings(self):
        """Save current settings to config file"""
        if not self.completed_entry or not self.thumbs_entry:
            return
            
        config = {
            "completed_folder": self.completed_entry.get(),
            "thumbnails_folder": self.thumbs_entry.get(),
            "move_completed": self.move_completed.get(),
            "move_thumbnails": self.move_thumbnails.get()
        }
        
        try:
            with open("file_mover_config.json", "w") as f:
                json.dump(config, f)
            self.set_destinations(config["completed_folder"], config["thumbnails_folder"])
        except Exception as e:
            self._log(f"⚠️ Failed to save file mover settings: {str(e)}")
            
    def _load_settings(self):
        """Load settings from config file"""
        try:
            if os.path.exists("file_mover_config.json"):
                with open("file_mover_config.json", "r") as f:
                    config = json.load(f)
                
                if self.completed_entry:
                    self.completed_entry.delete(0, tk.END)
                    self.completed_entry.insert(0, config.get("completed_folder", ""))
                
                if self.thumbs_entry:
                    self.thumbs_entry.delete(0, tk.END)
                    self.thumbs_entry.insert(0, config.get("thumbnails_folder", ""))
                
                self.move_completed.set(config.get("move_completed", True))
                self.move_thumbnails.set(config.get("move_thumbnails", True))
                
                self.set_destinations(
                    config.get("completed_folder", ""),
                    config.get("thumbnails_folder", "")
                )
        except Exception as e:
            self._log(f"⚠️ Failed to load file mover settings: {str(e)}")