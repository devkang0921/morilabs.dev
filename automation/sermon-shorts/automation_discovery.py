"""Public, bounded discovery for one operator-provisioned YouTube channel."""
from datetime import datetime, timezone
import http.client
import json
import math
import re
import xml.etree.ElementTree as ET

CHANNEL = re.compile(r'UC[A-Za-z0-9_-]{22}\Z')
VIDEO = re.compile(r'[A-Za-z0-9_-]{11}\Z')
ATOM = '{http://www.w3.org/2005/Atom}'
YT = '{http://www.youtube.com/xml/schemas/2015}'


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('invalid_timestamp')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('invalid_timestamp')
    return result.astimezone(timezone.utc)


def parse_feed(data, channel):
    if not CHANNEL.fullmatch(channel) or len(data) > 1024 * 1024:
        raise ValueError('invalid_discovery')
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('invalid_discovery_xml')
    root = ET.fromstring(data)
    if root.tag != ATOM + 'feed' or root.findtext(YT + 'channelId') != channel:
        raise ValueError('channel_mismatch')
    rows, seen = [], set()
    for entry in root.findall(ATOM + 'entry'):
        identity = entry.findtext(YT + 'videoId', '')
        if not VIDEO.fullmatch(identity) or entry.findtext(YT + 'channelId') != channel:
            raise ValueError('invalid_discovery_entry')
        published = entry.findtext(ATOM + 'published')
        timestamp(published)
        title = entry.findtext(ATOM + 'title', '')
        if not title or len(title) > 2000:
            raise ValueError('invalid_discovery_title')
        if identity not in seen:
            rows.append({'sourceVideoId': identity, 'title': title, 'publishedAt': published})
            seen.add(identity)
    if len(rows) > 100:
        raise ValueError('discovery_limit')
    return sorted(rows, key=lambda row: (timestamp(row['publishedAt']), row['sourceVideoId']))


def discover(channel):
    if not CHANNEL.fullmatch(channel):
        raise ValueError('channel_not_configured')
    connection = http.client.HTTPSConnection('www.youtube.com', timeout=30)
    try:
        connection.request('GET', '/feeds/videos.xml?channel_id=' + channel,
                           headers={'User-Agent': 'SermonAutomation/1.0'})
        response = connection.getresponse()
        body = response.read(1024 * 1024 + 1)
        if response.status != 200:
            raise ValueError('discovery_unavailable')
        return parse_feed(body, channel)
    finally:
        connection.close()


def metadata_from_api(value, identity):
    """Owner-authorized metadata; dimensions must be real streams, not thumbnails."""
    items = value.get('items') if isinstance(value, dict) else None
    if not isinstance(items, list) or len(items) != 1 or items[0].get('id') != identity:
        raise ValueError('metadata_mismatch')
    item = items[0]
    snippet, content = item.get('snippet', {}), item.get('contentDetails', {})
    duration = re.fullmatch(r'P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?',
                            str(content.get('duration', '')))
    if duration is None or not any(duration.groups()):
        raise ValueError('invalid_duration')
    seconds = sum(float(v or 0) * unit for v, unit in zip(duration.groups(), (86400, 3600, 60, 1)))
    streams = item.get('fileDetails', {}).get('videoStreams', [])
    stream = streams[0] if isinstance(streams, list) and streams else {}
    live = snippet.get('liveBroadcastContent')
    return {'id': identity, 'channel_id': snippet.get('channelId'), 'duration': seconds,
            'title': snippet.get('title', ''), 'width': stream.get('widthPixels'),
            'height': stream.get('heightPixels'), 'availability': item.get('status', {}).get('privacyStatus'),
            'live_status': 'not_live' if live == 'none' else 'is_live',
            'is_live': live == 'live', 'is_upcoming': live == 'upcoming'}


def inspect_video(identity):
    if not VIDEO.fullmatch(identity):
        raise ValueError('invalid_video')
    # Reuse the channel owner's readonly OAuth scope; no yt-dlp, cookies or new key.
    from youtube_oauth import authorized
    with authorized(lambda: None) as (headers, _):
        connection = http.client.HTTPSConnection('www.googleapis.com', timeout=30)
        try:
            connection.request('GET', '/youtube/v3/videos?part=snippet,contentDetails,status,fileDetails&id=' + identity,
                               headers=headers)
            response = connection.getresponse()
            data = response.read(1024 * 1024 + 1)
            if response.status != 200 or len(data) > 1024 * 1024:
                raise ValueError('metadata_unavailable')
            return metadata_from_api(json.loads(data), identity)
        except (OSError, http.client.HTTPException):
            raise ValueError('metadata_unavailable') from None
        finally:
            connection.close()


def eligibility(metadata, channel, generated_ids=()):
    """Conservative >3 minute landscape sermons only, never live/upcoming/Shorts."""
    if metadata.get('channel_id') != channel:
        return 'channel_mismatch'
    if metadata.get('id') in generated_ids:
        return 'generated_video'
    if (metadata.get('is_live') or metadata.get('is_upcoming') or
            metadata.get('live_status') not in ('not_live', 'was_live') or
            metadata.get('availability') not in (None, 'public')):
        return 'live_or_unavailable'
    duration = metadata.get('duration')
    if type(duration) not in (int, float) or not math.isfinite(duration) or not 181 <= duration <= 14400:
        return 'short_or_invalid_duration'
    width, height = metadata.get('width'), metadata.get('height')
    if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in (width, height)):
        return 'unverified_dimensions'
    if width <= height or '/shorts/' in str(metadata.get('webpage_url', '')):
        return 'short_or_portrait'
    title = str(metadata.get('title', '')).lower()
    if '#shorts' in title or '[sermon-automation]' in title:
        return 'generated_or_short_title'
    return None
