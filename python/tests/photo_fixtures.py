"""Real JPEGs, with or without EXIF, for the photo ingest tests."""
import io

from PIL import Image

GPS_IFD, EXIF_IFD = 0x8825, 0x8769


def jpeg(lat=None, lon=None, taken=None, edited=None, size=(640, 480)):
    exif = Image.Exif()
    if edited:
        exif[0x0132] = edited                                  # DateTime
    if taken:
        exif[EXIF_IFD] = {0x9003: taken}                       # DateTimeOriginal
    if lat is not None:
        exif[GPS_IFD] = {1: 'N' if lat >= 0 else 'S', 2: (abs(lat), 0.0, 0.0),
                         3: 'E' if lon >= 0 else 'W', 4: (abs(lon), 0.0, 0.0)}
    out = io.BytesIO()
    Image.new('RGB', size, (90, 140, 60)).save(out, 'JPEG', exif=exif)
    return out.getvalue()
