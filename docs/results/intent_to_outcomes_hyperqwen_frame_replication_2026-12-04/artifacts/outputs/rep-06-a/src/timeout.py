DEFAULT_TIMEOUT_SECONDS = 20

def timeout_seconds(config):
    value = config.get("timeout")
    return int(value) if value is not None else DEFAULT_TIMEOUT_SECONDS
