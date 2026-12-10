from .constants import MAX_PLATFORM_URL_LENGTH


def platform_url_length_error(value, *, field_label='Link'):
    if value and len(value) > MAX_PLATFORM_URL_LENGTH:
        return f'{field_label} must be {MAX_PLATFORM_URL_LENGTH} characters or fewer.'
    return None