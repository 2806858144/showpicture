import numpy as np


def _buffer_owner(image: np.ndarray) -> np.ndarray:
    while isinstance(image.base, np.ndarray):
        image = image.base
    return image


class PreviewCache:
    """Keep the latest composition, denoise, dehaze, filter and pre-local results for one preview size.

    The editor runs one preview task at a time. Export tasks do not use this cache.
    """

    def __init__(self, original: np.ndarray, *, preview: bool, source_cache=None, max_preview_edge: int = 1200):
        self.original = original
        self.preview = preview
        self.max_preview_edge = max_preview_edge if preview else None
        self.source_cache = source_cache
        self.byte_limit = ((14 if max_preview_edge < 1000 else 24) if preview else 112) * 1024 ** 2
        self._source_buffer = _buffer_owner(original)
        self._base_key = None
        self._base_image = None
        self._base_scale = 1.0
        self._key = None
        self._images = (None, None, None)
        self._scale = 1.0
        self._color_sources = [(None, None), (None, None)]
        self._filter_key = None
        self._filter_image = None
        self._pre_rotate_key = None
        self._pre_rotate_image = None
        self._styled_base_key = None
        self._styled_base_image = None
        self._local_key = None
        self._local_state = None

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

    def reuse_base(self, key):
        if key != self._base_key:
            self._base_key = key
            self._base_image = None
            self._base_scale = 1.0
            self._styled_base_key = None
            self._styled_base_image = None
        return self._base_image, self._base_scale

    def remember_base(self, key, image, scale):
        if image is not None:
            owner = _buffer_owner(image)
            size = 0 if id(owner) == id(self._source_buffer) else owner.nbytes
            if size <= self.byte_limit // 2:
                image.setflags(write=False)
                self._base_key = key
                self._base_image = image
                self._base_scale = scale
                return
        self._base_key = key
        self._base_image = None
        self._base_scale = scale

    def reuse(self, key):
        # Drop invalid results before re-rendering so they do not occupy working memory.
        composed, denoised, dehazed_full = self._images
        if self._key is None or key[0] != self._key[0]:
            composed = denoised = dehazed_full = None
            self._filter_key = self._filter_image = None
            self._pre_rotate_key = self._pre_rotate_image = None
            self._local_key = self._local_state = None
        elif key[1] != self._key[1]:
            denoised = dehazed_full = None
            self._filter_key = self._filter_image = None
            self._pre_rotate_key = self._pre_rotate_image = None
            self._local_key = self._local_state = None
        self._key = key
        self._images = (composed, denoised, dehazed_full)
        return self._images, self._scale

    def remember(self, images, scale):
        remaining = self.byte_limit
        counted = {id(self._source_buffer)}  # The original is already kept by the editor.
        if self._base_image is not None:
            base_owner = _buffer_owner(self._base_image)
            if id(base_owner) not in counted:
                remaining = max(0, remaining - base_owner.nbytes)
                counted.add(id(base_owner))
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

    def filter_full(self, key, build):
        if self._filter_key == key and self._filter_image is not None:
            return self._filter_image
        self._filter_key = None
        self._filter_image = None
        image = build()
        if image is not None and image.nbytes <= self.byte_limit // 2:
            image.setflags(write=False)
            self._filter_key = key
            self._filter_image = image
        return image

    def clear_filter(self):
        self._filter_key = None
        self._filter_image = None

    def reuse_pre_rotate(self, key):
        if self._pre_rotate_key == key and self._pre_rotate_image is not None:
            return self._pre_rotate_image
        self._pre_rotate_key = None
        self._pre_rotate_image = None
        return None

    def remember_pre_rotate(self, key, image):
        if image is not None and image.nbytes <= self.byte_limit // 2:
            image.setflags(write=False)
            self._pre_rotate_key = key
            self._pre_rotate_image = image
        else:
            self._pre_rotate_key = None
            self._pre_rotate_image = None

    def reuse_styled_base(self, key):
        if self._styled_base_key == key and self._styled_base_image is not None:
            return self._styled_base_image
        self._styled_base_key = None
        self._styled_base_image = None
        return None

    def remember_styled_base(self, key, image):
        if image is not None and image.nbytes <= self.byte_limit // 2:
            image.setflags(write=False)
            self._styled_base_key = key
            self._styled_base_image = image
        else:
            self._styled_base_key = None
            self._styled_base_image = None

    def reuse_pre_local(self, key):
        if self._local_key == key and self._local_state is not None:
            return self._local_state
        self._local_key = None
        self._local_state = None
        return None

    def remember_pre_local(self, key, image, face_count):
        if image is not None and image.nbytes <= self.byte_limit // 2:
            image.setflags(write=False)
            self._local_key = key
            self._local_state = (image, face_count)
        else:
            self._local_key = None
            self._local_state = None

    def clear_pre_local(self):
        self._local_key = None
        self._local_state = None
