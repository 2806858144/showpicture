import numpy as np


def _buffer_owner(image: np.ndarray) -> np.ndarray:
    while isinstance(image.base, np.ndarray):
        image = image.base
    return image


class PreviewCache:
    """Keep the latest composition, denoise and dehaze results for one preview size.

    The editor runs one preview task at a time. Export tasks do not use this cache.
    """

    def __init__(self, original: np.ndarray, *, preview: bool, source_cache=None):
        self.original = original
        self.preview = preview
        self.source_cache = source_cache
        self.byte_limit = (16 if preview else 112) * 1024 ** 2
        self._source_buffer = _buffer_owner(original)
        self._key = None
        self._images = (None, None, None)
        self._scale = 1.0
        self._color_sources = [(None, None), (None, None)]

    def color_source_limit(self, rotated):
        # A fine rotation can enlarge the frame even at the same preview resolution.
        return self.byte_limit * 3 // 4 if rotated else self.byte_limit // 2

    def color_sources(self, key, *, rotated, build):
        slot = int(rotated)
        cached_key, sources = self._color_sources[slot]
        if cached_key == key:
            return sources
        self._color_sources[slot] = (None, None)
        sources = build()
        self._color_sources[slot] = (key, sources)
        return sources

    def reuse(self, key):
        # Drop invalid results before re-rendering so they do not occupy working memory.
        composed, denoised, dehazed = self._images
        if self._key is None or key[0] != self._key[0]:
            composed = denoised = dehazed = None
        elif key[1] != self._key[1]:
            denoised = dehazed = None
        elif key[2] != self._key[2]:
            dehazed = None
        self._key = key
        self._images = (composed, denoised, dehazed)
        return self._images, self._scale

    def remember(self, images, scale):
        remaining = self.byte_limit
        counted = {id(self._source_buffer)}  # The original is already kept by the editor.
        retained = []
        # Prefer the latest usable stage when all intermediates would exceed the budget.
        for image in reversed(images):
            if image is not None:
                owner = _buffer_owner(image)
                size = 0 if id(owner) in counted else owner.nbytes
                if size <= remaining:
                    image.setflags(write=False)
                    remaining -= size
                    counted.add(id(owner))
                else:
                    image = None
            retained.append(image)
        self._images = tuple(reversed(retained))
        self._scale = scale
