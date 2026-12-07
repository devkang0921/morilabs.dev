"""Shared, explicit CC0 versus generated-music provenance validation."""
import re

MODEL = 'google/lyria-3-pro-preview'
GENERATED_LICENSE = 'LicenseRef-Google-Lyria'
GOOGLE_TERMS = 'https://ai.google.dev/gemini-api/terms'
TERMS_URLS = ['https://openrouter.ai/terms', GOOGLE_TERMS]
ID = re.compile(r'(?:cc0|ai-lyria)-[a-z0-9]+(?:-[a-z0-9]+)*')


def valid_id(value):
    return isinstance(value, str) and len(value) <= 100 and ID.fullmatch(value) is not None


def licensed(row):
    """Provider terms are not a CC0 declaration or copyright-clearance guarantee."""
    identity = row.get('id', '')
    if not valid_id(identity) or row.get('attributionRequired') is not False:
        return False
    if identity.startswith('cc0-'):
        return (row.get('license') == 'CC0-1.0' and
                row.get('licenseUrl') == 'https://creativecommons.org/publicdomain/zero/1.0/')
    provenance = row.get('provenance')
    return (row.get('license') == GENERATED_LICENSE and row.get('licenseUrl') == GOOGLE_TERMS and
            isinstance(provenance, dict) and
            set(provenance) == {'type', 'provider', 'model', 'revision', 'promptSha256', 'termsUrls'} and
            provenance.get('type') == 'ai-generated' and
            provenance.get('provider') == 'openrouter' and provenance.get('model') == MODEL and
            isinstance(provenance.get('revision'), str) and
            re.fullmatch(r'[a-f0-9]{32}', provenance['revision']) is not None and
            identity == 'ai-lyria-' + provenance['revision'] and
            isinstance(provenance.get('promptSha256'), str) and
            re.fullmatch(r'[a-f0-9]{64}', provenance['promptSha256']) is not None and
            provenance.get('termsUrls') == TERMS_URLS)
