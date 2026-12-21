from pathlib import Path


class Storage:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def resolve(self, relative: str) -> Path:
        path = Path(relative)
        if path.is_absolute() or not relative or ".." in path.parts:
            raise ValueError("invalid storage path")
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError("storage path escapes root")
        return target

    def ready(self) -> bool:
        # Do not create a file on every probe; deployment mounts a writable private volume.
        import os

        return self.root.is_dir() and os.access(self.root, os.R_OK | os.W_OK | os.X_OK)
