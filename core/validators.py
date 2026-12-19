"""Reusable field validators."""

import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible
from PIL import Image, UnidentifiedImageError


@deconstructible
class ImageUploadValidator:
    """Validate an uploaded image by size, extension *and* actual content.

    Checking the extension or the browser-supplied ``Content-Type`` alone is
    worthless - both are attacker controlled. Decoding the header with Pillow is
    what proves the bytes really are an image of an allowed format, which stops
    a polyglot file (a valid PNG header followed by a PHP/SVG payload) from
    being stored and later served back from the media domain.

    ``@deconstructible`` so the validator can be referenced from a model field
    without making every settings change a new migration.
    """

    #: Pillow format name -> acceptable file extensions.
    FORMAT_EXTENSIONS = {
        "JPEG": {".jpg", ".jpeg"},
        "PNG": {".png"},
        "WEBP": {".webp"},
    }

    def __init__(self, max_bytes=None, allowed_extensions=None):
        self.max_bytes = max_bytes
        self.allowed_extensions = allowed_extensions

    @property
    def _max_bytes(self):
        return self.max_bytes or settings.MAX_UPLOAD_SIZE_BYTES

    @property
    def _allowed_extensions(self):
        extensions = self.allowed_extensions or settings.ALLOWED_IMAGE_EXTENSIONS
        return {f".{extension.lower().lstrip('.')}" for extension in extensions}

    def __call__(self, value):
        self._validate_size(value)
        extension = self._validate_extension(value)
        self._validate_content(value, extension)

    def _validate_size(self, value):
        size = getattr(value, "size", None)
        if size is not None and size > self._max_bytes:
            raise ValidationError(
                f"Image is {size // 1024} KB; the maximum is {self._max_bytes // 1024} KB.",
                code="image_too_large",
            )

    def _validate_extension(self, value):
        extension = Path(getattr(value, "name", "") or "").suffix.lower()
        if extension not in self._allowed_extensions:
            allowed = ", ".join(sorted(self._allowed_extensions))
            raise ValidationError(
                f"Unsupported file extension '{extension or 'none'}'. Allowed: {allowed}.",
                code="invalid_extension",
            )
        return extension

    def _validate_content(self, value, extension):
        try:
            value.seek(0)
            with Image.open(value) as image:
                image_format = image.format
                # verify() detects truncated/corrupt data; it consumes the file,
                # so nothing may read the handle afterwards without seeking.
                image.verify()
        except (UnidentifiedImageError, OSError, ValueError):
            raise ValidationError(
                "The uploaded file is not a readable image.",
                code="invalid_image",
            ) from None
        finally:
            value.seek(0)

        if image_format not in self.FORMAT_EXTENSIONS:
            raise ValidationError(
                f"Unsupported image format '{image_format}'.",
                code="invalid_image_format",
            )
        if extension not in self.FORMAT_EXTENSIONS[image_format]:
            # A .png that is really a JPEG is either a confused client or an
            # attempt to smuggle content past an extension-based filter.
            raise ValidationError(
                f"File extension '{extension}' does not match its real format '{image_format}'.",
                code="extension_format_mismatch",
            )

    def __eq__(self, other):
        return (
            isinstance(other, ImageUploadValidator)
            and self.max_bytes == other.max_bytes
            and self.allowed_extensions == other.allowed_extensions
        )


validate_image_upload = ImageUploadValidator()


@deconstructible
class UploadTo:
    """Generate an opaque, collision-free storage path.

    The client-supplied filename never reaches the filesystem: it may contain
    traversal sequences, be absurdly long, or leak information. A UUID keeps
    paths predictable and prevents one upload from overwriting another.
    """

    def __init__(self, prefix):
        self.prefix = prefix.strip("/")

    def __call__(self, instance, filename):
        extension = Path(filename).suffix.lower() or ".jpg"
        return f"{self.prefix}/{uuid.uuid4().hex}{extension}"

    def __eq__(self, other):
        return isinstance(other, UploadTo) and self.prefix == other.prefix
