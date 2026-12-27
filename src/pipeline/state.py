import json
from pathlib import Path


class FileState:
    """Remembers which input files were processed, so re-runs can skip them.

    State format: {"file name": modified time when it was processed}.
    A file needs processing if it was never processed, or if it changed since
    (re-extracted with the same name but new data).
    """

    def __init__(self, state_file):
        self.state_file = Path(state_file)
        self.processed = {}

    def load(self):
        if self.state_file.exists():
            with open(self.state_file, 'r', encoding='utf-8') as f:
                self.processed = json.load(f)
        else:
            self.processed = {}
        return self

    def needs_processing(self, file_path):
        file_path = Path(file_path)
        return self.processed.get(file_path.name) != file_path.stat().st_mtime

    def mark_processed(self, file_path):
        # Call this only after the output file was written. It saves right
        # away, so a crash halfway through a run keeps the progress so far.
        file_path = Path(file_path)
        self.processed[file_path.name] = file_path.stat().st_mtime
        self.save()

    def save(self):
        # Write to a temporary file first, then swap it in. If the program
        # crashes while writing, the real state file is left untouched.
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        temp_file = self.state_file.with_suffix('.tmp')
        with open(temp_file, 'w', encoding='utf-8') as f:
            json.dump(self.processed, f, indent=4, sort_keys=True)
        temp_file.replace(self.state_file)
