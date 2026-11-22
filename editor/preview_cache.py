import numpy as np


def _buffer_owner(image: np.ndarray) -> np.ndarray:
    while isinstance(image.base, np.ndarray):
        image = image.base
    return image


class PreviewCache:
    """Keep the latest composition, denoise and dehaze results for one preview size.

    The editor runs one preview task at a time. Export tasks do not use this cache.
    """

    def __init__(self, original: np.ndarray, *, preview: bool):
        self.original = original
        self.preview = preview
        self.byte_limit = (16 if preview else 112) * 1024 ** 2
        self._source_buffer = _buffer_owner(original)
        self._key = None
        self._images = (None, None, None)
        self._scale = 1.0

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
