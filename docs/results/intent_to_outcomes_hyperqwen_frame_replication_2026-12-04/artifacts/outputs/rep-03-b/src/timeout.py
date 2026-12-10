DEFAULT_TIMEOUT_SECONDS = 20

def timeout_seconds(config):
    value = config.get("timeout")
    return int(value) if value else DEFAULT_TIMEOUT_SECONDS
