from urllib.parse import urlsplit

ACADEMY_HOSTS = ("academy.towardsai.net", "academy.towardsai.com")


def host_is_allowed(host: str, allowed_hosts: tuple[str, ...]) -> bool:
    host = host.lower()
    configured = {item.lower() for item in allowed_hosts}
    if not host:
        return False
    if host in configured:
        return True
    # An apex in the public helper's list must not opt a restricted Academy in.
    if any(host == academy or host.endswith("." + academy) for academy in ACADEMY_HOSTS):
        return False
    return any(host.endswith("." + item) for item in configured if item)


def browser_url_is_allowed(
    url: str, allowed_hosts: tuple[str, ...], allowed_origins: tuple[str, ...]
) -> bool:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        return False
    if not host_is_allowed(host, allowed_hosts):
        return False
    origin = f"{parsed.scheme}://{parsed.netloc.lower()}"
    return origin in allowed_origins or "*" in allowed_origins
