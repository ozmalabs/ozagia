DEFAULT_TIMEOUT_SECONDS = 30


def timeout_seconds(config):
    value = config.get("timeout")
    return int(value) if value else DEFAULT_TIMEOUT_SECONDS
