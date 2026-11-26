import json

import numpy as np

from tone.styles import ColorFeatures


class ToneStyleStore:
    LEGACY_KEY = "colorFeatures/v1"
    CURRENT_KEY = "colorFeatures/v2"

    def __init__(self, preferences):
        self.preferences = preferences
        self.styles = {}
        for name, record in self._read(self.LEGACY_KEY).items():
            try:
                features = ColorFeatures(**record)
                if np.isfinite(features.vector()).all():
                    self.styles[name] = features
            except (TypeError, ValueError):
                continue
        self.records = self._read(self.CURRENT_KEY)
        self.styles.update(self.records)

    def _read(self, key):
        try:
            records = json.loads(self.preferences.value(key, "{}", type=str))
        except (TypeError, ValueError):
            return {}
        return records if isinstance(records, dict) else {}

    def _write(self, key, records):
        self.preferences.setValue(key, json.dumps(records, ensure_ascii=False))

    def save(self, name, record) -> None:
        self.records[name] = self.styles[name] = record
        self._write(self.CURRENT_KEY, self.records)

    def remove(self, name) -> None:
        legacy = self._read(self.LEGACY_KEY)
        if name in legacy:
            del legacy[name]
            self._write(self.LEGACY_KEY, legacy)
        current = self._read(self.CURRENT_KEY)
        if name in current:
            del current[name]
            self._write(self.CURRENT_KEY, current)
        self.records.pop(name, None)
        self.styles.pop(name, None)
