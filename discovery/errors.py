"""A platform list failed. The message never carries a token or an API key."""

#Boundary translation — wrap foreign failures (httpx) into a domain error at the edge, catch only that type where the policy lives (poll_once)
class DiscoveryError(Exception):
    """One discovery API refused the look or returned no list."""


def wire_failed(platform: str, exc: BaseException) -> DiscoveryError:
    """Wrap a transport or JSON failure without echoing URLs, tokens, or keys."""
    return DiscoveryError(f"{platform} list failed: {type(exc).__name__}")
