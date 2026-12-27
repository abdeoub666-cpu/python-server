"""Safe handling of uploaded product pictures."""
import io

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 30_000_000
MAX_SIDE = 1200
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class ImageError(Exception):
    pass


def process_image(uploaded, max_side=MAX_SIDE):
    """Checks that the file is a real picture, then returns a clean, resized JPEG as bytes.
    Re-encoding also removes hidden metadata and anything that is not pixels."""
    if uploaded.size > MAX_UPLOAD_BYTES:
        raise ImageError("حجم الصورة أكبر من 8 ميغابايت.")
    try:
        img = Image.open(uploaded)
        if img.format not in ALLOWED_FORMATS:
            raise ImageError("الصيغ المسموحة: JPG وPNG وWEBP.")
        if img.width * img.height > MAX_PIXELS:
            raise ImageError("أبعاد الصورة كبيرة جداً.")
        img.draft("RGB", (max_side, max_side))  # cheap downscale while loading JPEG
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            background = Image.new("RGB", img.size, (255, 255, 255))
            background.paste(img, mask=img.split()[-1])
            img = background
        else:
            img = img.convert("RGB")
        img.thumbnail((max_side, max_side))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=82, optimize=True)
        return out.getvalue()
    except ImageError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ImageError("هذا الملف ليس صورة صالحة.")
