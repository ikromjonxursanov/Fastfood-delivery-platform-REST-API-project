"""Upload validation.

An image field that trusts the filename or the browser's Content-Type is a file
upload vulnerability. These tests assert that the *bytes* are what decides.
"""

import io

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from core.testing import assert_error
from core.validators import UploadTo, validate_image_upload

pytestmark = pytest.mark.django_db

ITEMS_URL = reverse("v1:menu:menuitem-list")


def image_bytes(fmt="PNG", size=(16, 16), colour=(255, 0, 0)):
    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, format=fmt)
    return buffer.getvalue()


def upload(name, content, content_type="image/png"):
    return SimpleUploadedFile(name, content, content_type=content_type)


class TestValidator:
    def test_accepts_a_real_png(self):
        validate_image_upload(upload("dish.png", image_bytes("PNG")))

    def test_accepts_a_real_jpeg(self):
        validate_image_upload(upload("dish.jpg", image_bytes("JPEG"), "image/jpeg"))

    def test_rejects_a_disallowed_extension(self):
        with pytest.raises(ValidationError, match="Unsupported file extension"):
            validate_image_upload(upload("payload.svg", image_bytes("PNG"), "image/svg+xml"))

    def test_rejects_a_script_disguised_as_an_image(self):
        """The classic polyglot: .png name, executable payload inside."""
        with pytest.raises(ValidationError, match="not a readable image"):
            validate_image_upload(upload("evil.png", b"<?php system($_GET['c']); ?>"))

    def test_rejects_a_lying_content_type(self):
        """A browser-declared image/png over non-image bytes must not pass."""
        with pytest.raises(ValidationError):
            validate_image_upload(upload("evil.png", b"not an image at all", "image/png"))

    def test_rejects_an_extension_that_does_not_match_the_real_format(self):
        with pytest.raises(ValidationError, match="does not match its real format"):
            validate_image_upload(upload("actually-jpeg.png", image_bytes("JPEG")))

    def test_rejects_an_oversized_image(self, settings):
        settings.MAX_UPLOAD_SIZE_BYTES = 128

        with pytest.raises(ValidationError, match="maximum"):
            validate_image_upload(upload("big.png", image_bytes("PNG", size=(400, 400))))

    def test_leaves_the_file_readable_afterwards(self):
        """verify() consumes the handle; storage must still be able to read it."""
        uploaded = upload("dish.png", image_bytes("PNG"))

        validate_image_upload(uploaded)

        assert uploaded.read(8) == b"\x89PNG\r\n\x1a\n"


class TestUploadPath:
    def test_the_client_filename_never_reaches_storage(self):
        path = UploadTo("menu")(None, "../../etc/passwd.png")

        assert path.startswith("menu/")
        assert ".." not in path
        assert path.endswith(".png")

    def test_two_uploads_of_the_same_name_do_not_collide(self):
        generate = UploadTo("menu")

        assert generate(None, "a.png") != generate(None, "a.png")


class TestUploadEndpoint:
    def test_admin_can_upload_a_valid_image(self, auth, admin, category):
        response = auth(admin).post(
            ITEMS_URL,
            {
                "category": category.pk,
                "name": "Pizza",
                "price": "50000.00",
                "stock": 3,
                "image": upload("pizza.png", image_bytes("PNG")),
            },
            format="multipart",
        )

        assert response.status_code == 201, response.data
        assert response.data["image"].endswith(".png")

    def test_a_malicious_upload_is_rejected_with_a_field_error(self, auth, admin, category):
        response = auth(admin).post(
            ITEMS_URL,
            {
                "category": category.pk,
                "name": "Pizza",
                "price": "50000.00",
                "stock": 3,
                "image": upload("shell.png", b"<?php echo 1; ?>"),
            },
            format="multipart",
        )

        assert_error(response, 400)
