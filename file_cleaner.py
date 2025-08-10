# file_cleaner_final.py
import os
import logging
import threading
from send2trash import send2trash
import tkinter as tk
from tkinter import messagebox
from collections import defaultdict

class FileCleaner:
    def __init__(self, logger=None):
        self.logger = logger
        self.enabled = False
        self.use_trash = True
        self.first_time = True
        self.min_size_mb = 5
        self.max_size_mb = 12288
        self.file_operations = defaultdict(int)  # Tracks operations per file
        self.expected_resolutions = defaultdict(int)  # Tracks expected encodes per file
        self.lock = threading.Lock()
        
    def _log(self, message):
        if self.logger:
            self.logger(message)
            
    def register_resolutions(self, filepath, count):
        """Register how many resolutions will be encoded for this file"""
        with self.lock:
            self.expected_resolutions[filepath] = count
            self._log(f"📊 Registered {count} resolutions for: {os.path.basename(filepath)}")
            
    def register_operation_start(self, filepath):
        """Call when starting each encode operation"""
        with self.lock:
            self.file_operations[filepath] += 1
            self._log(f"⏯️ Started operation on: {os.path.basename(filepath)} (total: {self.file_operations[filepath]})")
            
    def register_operation_complete(self, filepath):
        """Call when each encode operation completes"""
        with self.lock:
            if filepath in self.file_operations:
                self.file_operations[filepath] -= 1
                remaining = self.file_operations[filepath]
                self._log(f"⏹️ Completed operation on: {os.path.basename(filepath)} (remaining: {remaining})")
                
                # Check if all operations are done
                if remaining <= 0 and filepath in self.expected_resolutions:
                    expected = self.expected_resolutions[filepath]
                    if self.file_operations[filepath] == 0:
                        del self.file_operations[filepath]
                        del self.expected_resolutions[filepath]
                        self._log(f"🏁 All operations completed for: {os.path.basename(filepath)}")
                        return True
            return False
            
    def show_first_time_warning(self, parent):
        """Show confirmation dialog when deletion is first enabled"""
        if not self.first_time:
            return True
            
        self.first_time = False
        msg = (
            "WARNING: Source file deletion is enabled.\n\n"
            f"This will move files ({self.min_size_mb}MB - {self.max_size_mb/1024:.0f}GB) to recycle bin after successful encoding.\n"
            "Make sure your output files are verified before enabling this.\n\n"
            "Do you want to continue?"
        )
        root = tk.Tk()
        root.withdraw()
        result = messagebox.askyesno("First Time Warning", msg)
        root.destroy()
        return result
        
    def verify_file_size(self, filepath):
        """Check if file size is within safe bounds"""
        try:
            size_mb = os.path.getsize(filepath) / (1024 * 1024)
            if size_mb < self.min_size_mb:
                self._log(f"⚠️ File too small to delete ({size_mb:.1f}MB < {self.min_size_mb}MB): {os.path.basename(filepath)}")
                return False
            if size_mb > self.max_size_mb:
                self._log(f"⚠️ File too large to delete ({size_mb:.1f}MB > {self.max_size_mb}MB): {os.path.basename(filepath)}")
                return False
            return True
        except Exception as e:
            self._log(f"⚠️ Could not verify file size for {filepath}: {str(e)}")
            return False
            
    def delete_file(self, filepath):
        """Modified to only delete when safe"""
        try:
            with self.lock:
                if filepath in self.file_operations or filepath in self.expected_resolutions:
                    self._log(f"🛑 Deletion blocked - operations pending for: {os.path.basename(filepath)}")
                    return False
                    
            # Rest of original delete_file implementation...
            return self._safe_delete(filepath)
            
        except Exception as e:
            self._log(f"🔥 Critical deletion error: {str(e)}")
            return False
            
    def _check_permissions(self, filepath):
        """Ensure we have permission to delete the file"""
        try:
            return os.access(filepath, os.W_OK)
        except Exception as e:
            self._log(f"⚠️ Permission check failed for {filepath}: {str(e)}")
            return False
        
    def _safe_delete(self, filepath):
        """Actual deletion logic with all safety checks"""
        if not self.enabled:
            self._log("ℹ️ Deletion skipped: auto-delete disabled")
            return False
            
        if not filepath or not isinstance(filepath, str):
            self._log("⚠️ Invalid file path provided")
            return False
            
        if not os.path.exists(filepath):
            self._log(f"⚠️ File not found: {filepath}")
            return False
            
        if not self.verify_file_size(filepath):
            return False
            
        if not self._check_permissions(filepath):
            return False
            
        file_size = os.path.getsize(filepath) / (1024 * 1024)
        file_name = os.path.basename(filepath)
        
        if self.use_trash:
            self._log(f"♻️ Moving to recycle bin: {file_name} ({file_size:.2f}MB)")
            send2trash(filepath)
            self._log(f"✅ Moved to recycle bin: {file_name}")
        else:
            self._log(f"⚠️ Permanent deletion: {file_name} ({file_size:.2f}MB)")
            os.remove(filepath)
            self._log(f"❌ Permanently deleted: {file_name}")
            
        return True