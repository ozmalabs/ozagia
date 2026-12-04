DEFAULT_RETRIES = 5


def max_retries(config):
    value = config.get("max_retries")
    return int(value) if value else DEFAULT_RETRIES
