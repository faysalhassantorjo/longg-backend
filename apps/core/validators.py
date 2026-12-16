"""
Core validation utilities for file uploads and media handling.
Provides size validation, MIME type checks, image verification via Pillow,
and filename sanitization to prevent security vulnerabilities.
"""

import os
import re
from PIL import Image
from django.core.exceptions import ValidationError

ALLOWED_IMAGE_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp'}
ALLOWED_IMAGE_MIME_TYPES = {
    'image/jpeg',
    'image/pjpeg',
    'image/png',
    'image/webp',
}
MAX_IMAGE_SIZE_MB = 5
MAX_IMAGE_SIZE_BYTES = MAX_IMAGE_SIZE_MB * 1024 * 1024

ALLOWED_VIDEO_EXTENSIONS = {'mp4', 'mov', 'webm'}
ALLOWED_VIDEO_MIME_TYPES = {
    'video/mp4',
    'video/quicktime',
    'video/webm',
}
MAX_VIDEO_SIZE_MB = 20
MAX_VIDEO_SIZE_BYTES = MAX_VIDEO_SIZE_MB * 1024 * 1024

MAX_VARIANT_IMAGES = 10
MAX_REVIEW_MEDIA_FILES = 5


def sanitize_filename(filename: str) -> str:
    """
    Sanitize uploaded filename to prevent directory traversal and harmful characters.
    """
    basename = os.path.basename(filename or "file")
    # Remove null bytes and non-printable characters
    basename = basename.replace("\x00", "")
    # Normalize characters: allow alphanumerics, dots, dashes, underscores
    clean_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', basename)
    # Ensure there's an extension
    if not clean_name or clean_name.startswith('.'):
        clean_name = f"upload_{clean_name}".strip('.')
    return clean_name


def validate_image_file(file, max_size_mb: int = MAX_IMAGE_SIZE_MB) -> None:
    """
    Validate that an uploaded file is a valid image:
    1. Size within limit
    2. Allowed extension
    3. Allowed MIME type
    4. Image integrity check using Pillow
    """
    if not file:
        return

    max_bytes = max_size_mb * 1024 * 1024
    if file.size > max_bytes:
        raise ValidationError(
            f"Image file size ({file.size / (1024 * 1024):.1f}MB) exceeds the {max_size_mb}MB limit."
        )

    file.name = sanitize_filename(file.name)
    ext = file.name.rsplit('.', 1)[-1].lower() if '.' in file.name else ''
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError(
            f"Unsupported image extension '{ext}'. Allowed extensions: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}."
        )

    content_type = getattr(file, 'content_type', '').lower()
    if content_type and content_type not in ALLOWED_IMAGE_MIME_TYPES:
        raise ValidationError(
            f"Unsupported image MIME type '{content_type}'."
        )

    # Verify actual image content with Pillow
    try:
        current_pos = file.tell()
    except Exception:
        current_pos = 0

    try:
        image = Image.open(file)
        image.verify()
    except Exception as e:
        raise ValidationError(f"Invalid or corrupted image file: {e}")
    finally:
        try:
            file.seek(current_pos)
        except Exception:
            pass


def validate_video_file(file, max_size_mb: int = MAX_VIDEO_SIZE_MB) -> None:
    """
    Validate that an uploaded file is an allowed video:
    1. Size within limit
    2. Allowed extension
    3. Allowed MIME type
    """
    if not file:
        return

    max_bytes = max_size_mb * 1024 * 1024
    if file.size > max_bytes:
        raise ValidationError(
            f"Video file size ({file.size / (1024 * 1024):.1f}MB) exceeds the {max_size_mb}MB limit."
        )

    file.name = sanitize_filename(file.name)
    ext = file.name.rsplit('.', 1)[-1].lower() if '.' in file.name else ''
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise ValidationError(
            f"Unsupported video extension '{ext}'. Allowed extensions: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}."
        )

    content_type = getattr(file, 'content_type', '').lower()
    if content_type and content_type not in ALLOWED_VIDEO_MIME_TYPES:
        raise ValidationError(
            f"Unsupported video MIME type '{content_type}'."
        )


def validate_media_file(file, image_max_mb: int = MAX_IMAGE_SIZE_MB, video_max_mb: int = MAX_VIDEO_SIZE_MB) -> str:
    """
    Validate an uploaded file that could be either image or video.
    Returns detected media type: 'image' or 'video'.
    """
    if not file:
        raise ValidationError("No file provided.")

    file.name = sanitize_filename(file.name)
    ext = file.name.rsplit('.', 1)[-1].lower() if '.' in (file.name or '') else ''

    if ext in ALLOWED_VIDEO_EXTENSIONS:
        validate_video_file(file, max_size_mb=video_max_mb)
        return 'video'
    elif ext in ALLOWED_IMAGE_EXTENSIONS:
        validate_image_file(file, max_size_mb=image_max_mb)
        return 'image'
    else:
        raise ValidationError(
            f"File '{file.name}' has an unsupported file format. "
            f"Allowed image formats: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}; "
            f"allowed video formats: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}."
        )
