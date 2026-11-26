from collections import deque

from .pipeline import EditSettings


class EditHistory:
    """Undo snapshots and the edit group currently in progress."""

    def __init__(self, limit: int = 60):
        self.undo_stack: deque[EditSettings] = deque(maxlen=limit)
        self.redo_stack: deque[EditSettings] = deque(maxlen=limit)
        self.group_start = None
        self.group_source = None

    def clear(self) -> None:
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.group_start = self.group_source = None

    def begin(self, current: EditSettings, source=None) -> None:
        self.group_start = current
        self.group_source = source

    def finish(self, current: EditSettings) -> EditSettings | None:
        previous = self.group_start
        self.group_start = self.group_source = None
        if previous is not None and previous != current:
            self.record(previous)
        return previous

    def capture(self, previous: EditSettings, source=None) -> None:
        if self.group_start is not None:
            return
        if source is None:
            self.record(previous)
        else:
            self.begin(previous, source)

    def record(self, previous: EditSettings) -> None:
        self.undo_stack.append(previous)
        self.redo_stack.clear()

    def has_pending(self, current: EditSettings) -> bool:
        return self.group_source is not None and self.group_start != current

    def step(self, current: EditSettings, *, redo: bool = False) -> EditSettings | None:
        source, destination = (self.redo_stack, self.undo_stack) if redo else (self.undo_stack, self.redo_stack)
        if not source:
            return None
        destination.append(current)
        return source.pop()
