"""Build a manual-text render manifest, retaining legacy carousel compatibility.

This module does not download media, render, publish, or modify collection files.
New callers need no Instagram collection or image-card selection.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re

KST = timezone(timedelta(hours=9))


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Timestamp must be an ISO string with a timezone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timestamp must include a timezone")
    return result


def build_manual_composition(sermon, ending_text='', ending_texts=None):
    """Compose a clip without Instagram, title cards, or external assets.

    The caller supplies clip/source bounds before rendering. This is the default
    path for new requests; the carousel builder below remains for old callers.
    """
    from ending_slide import normalize_text, normalize_endings
    text = normalize_text(ending_text)
    endings = ({'endingTexts': normalize_endings({'endingTexts': ending_texts})}
               if ending_texts is not None else {'endingText': text})
    return {
        'status': 'ready', 'title': sermon.get('title', ''),
        'videoId': sermon.get('videoId'), **endings,
        'segments': [{'kind': 'sermon'}],
        'upload': {'privacyStatus': 'private', 'autoPublish': False},
    }


def build_composition(sermon, posts=None, image_dir=None, ending_indices=None, now=None,
                      *, ending_text=None, ending_texts=None):
    """Choose the newest post after the sermon in its Sunday–Saturday week.

    ending_indices are 1-based carousel positions, excluding title position 1.
    Poll waiting results after each daily Instagram collection, not just Sunday.
    Persist a ready manifest once per clip so later posts cannot change it.
    """
    if posts is None or ending_text is not None or ending_texts is not None:
        return build_manual_composition(sermon, '' if ending_text is None else ending_text,
                                        ending_texts=ending_texts)
    published = timestamp(sermon["publishedAt"])
    current = timestamp(now)
    if published.astimezone(KST).weekday() != 6:
        raise ValueError("Expected a Sunday sermon")
    if current < published:
        raise ValueError("Sermon publication is in the future")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", sermon["videoId"]):
        raise ValueError("Invalid YouTube video ID")
    if not isinstance(posts, list):
        raise ValueError("Instagram collection must be a list")
    week_end = published.astimezone(KST).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(days=7)
    candidates = []
    for post in posts:
        if not isinstance(post, dict):
            continue
        try:
            taken = timestamp(post.get("taken_at"))
        except (ValueError, TypeError):
            continue
        if published <= taken < week_end and taken <= current:
            candidates.append((taken, post))
    if not candidates:
        status = "needs_review" if current >= week_end else "waiting_for_instagram"
        return {"status": status, "reason": "No new post in the sermon week"}

    # Do not fall back to an older post if the newest one's download is incomplete.
    post = max(candidates, key=lambda pair: pair[0])[1]
    post_id = str(post.get("id", ""))
    if not re.fullmatch(r"\d+(?:_\d+)?", post_id):
        raise ValueError("Invalid Instagram post ID")
    resources = post.get("resources")
    if not isinstance(resources, list) or len(resources) < 2:
        return {"status": "needs_review", "reason": "Latest post is not a slide carousel"}
    paths = [Path(image_dir) / f"{post_id}_{i}.jpg" for i in range(1, len(resources) + 1)]
    if any(not path.is_file() or path.stat().st_size == 0 for path in paths):
        return {"status": "waiting_for_images", "instagramPostId": post_id}
    if not ending_indices:
        return {"status": "needs_card_selection", "instagramPostId": post_id}
    if (
        not isinstance(ending_indices, list)
        or not 1 <= len(ending_indices) <= 2
        or any(type(i) is not int or not 2 <= i <= len(paths) for i in ending_indices)
        or len(set(ending_indices)) != len(ending_indices)
    ):
        raise ValueError("Select 1–2 distinct ending cards, excluding title card 1")

    return {
        "status": "ready",
        "videoId": sermon["videoId"],
        "instagramPostId": post_id,
        "segments": [
            {"kind": "title_card", "image": str(paths[0]), "durationSeconds": 1},
            {"kind": "sermon", "targetDurationSeconds": [30, 50]},
            *[
                {"kind": "ending_card", "image": str(paths[i - 1]),
                 "durationSeconds": 3, "allowedDurationSeconds": [2, 4]}
                for i in ending_indices
            ],
        ],
        "audio": {
            "sermonStartsAtSeconds": 0,
            "continueSermonAudioAcrossTitleCut": True,
            "musicSource": "YouTube Audio Library",
            "requireLicenseCheck": True,
            "duckMusicDuringSpeech": True,
            "fadeOutAtEnd": True,
        },
        "upload": {"privacyStatus": "private", "autoPublish": False},
    }
