"""Shared validation for persisted body title and caption font sizes."""

def normalize_body_fonts(value):
    title = value.get('bodyTitleFontSize')
    caption = value.get('bodyCaptionFontSize', 78)
    if title is not None and (type(title) is not int or not 24 <= title <= 180):
        raise ValueError('Invalid body title font size')
    if type(caption) is not int or not 32 <= caption <= 120:
        raise ValueError('Invalid body caption font size')
    return {'bodyTitleFontSize': title, 'bodyCaptionFontSize': caption}


def caption_line_units(size):
    normalize_body_fonts({'bodyCaptionFontSize': size})
    return 22 * 78 / size
