# encode_tracker.py
import os
import json
import hashlib

class EncodeTracker:
    def __init__(self, tracking_file, logger=None):
        self.tracking_file = tracking_file
        self.encoded_files = {}  # {hash: [res1, res2, ...]}
        self.logger = logger
        self.load()

    def compute_hash(self, filepath, block_size=65536):
        filepath = os.path.abspath(filepath)
        sha256 = hashlib.sha256()
        try:
            if not os.path.exists(filepath):
                self._log(f"❌ File not found for hashing: {filepath}")
                return None
            self._log(f"[Tracker] Computing hash for: {filepath}")
            with open(filepath, "rb") as f:
                for block in iter(lambda: f.read(block_size), b""):
                    sha256.update(block)
            return sha256.hexdigest()
        except Exception as e:
            self._log(f"[Tracker] Error hashing file: {e}")
            return None

    def _log(self, message):
        if self.logger:
            self.logger(message)

    def load(self):
        if os.path.exists(self.tracking_file):
            try:
                with open(self.tracking_file, "r") as f:
                    self.encoded_files = json.load(f)
            except Exception as e:
                self._log(f"[Tracker] Failed to load tracking file: {e}")
                self.encoded_files = {}

    def save(self):
        try:
            with open(self.tracking_file, "w") as f:
                json.dump(self.encoded_files, f, indent=2)
        except Exception as e:
            self._log(f"[Tracker] Failed to save tracking file: {e}")

    def has_encoded(self, full_in, resolution):
        file_hash = self.compute_hash(full_in)
        return resolution in self.encoded_files.get(file_hash, []) if file_hash else False

    def mark_encoded(self, full_in, resolution):
        file_hash = self.compute_hash(full_in)
        if file_hash:
            self.encoded_files.setdefault(file_hash, [])
            if resolution not in self.encoded_files[file_hash]:
                self.encoded_files[file_hash].append(resolution)
                self.save()
