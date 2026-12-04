import tempfile
from pathlib import Path


def temporary_upload(upload, suffix):
    temporary = tempfile.NamedTemporaryFile(
        prefix="storyframe_upload_", suffix=suffix, delete=False
    )
    path = Path(temporary.name)
    try:
        with temporary:
            for chunk in upload.chunks():
                temporary.write(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return path
