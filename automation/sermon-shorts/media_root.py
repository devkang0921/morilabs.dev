"""Private operator-configured media directory; never a browser/request argument."""
import os
from pathlib import Path
import sys


def media_root():
    default = (Path.home() / 'Documents' / 'sermon-shorts-media' if sys.platform == 'darwin'
               else Path('/home/ubuntu/sermon-shorts-media'))
    root = Path(os.environ.get('SERMON_SHORTS_MEDIA_ROOT', str(default)))
    if not root.is_absolute() or '..' in root.parts:
        raise ValueError('SERMON_SHORTS_MEDIA_ROOT must be an absolute private directory')
    return root
