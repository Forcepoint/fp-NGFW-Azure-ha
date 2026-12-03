"""Azure cloud integration for HA script.

Provides HTTP session management with retry logic.
"""
from typing import Collection

import requests
import requests.adapters
import urllib3.util.retry


ARM_RETRY_STATUSES = (409, 429, 500, 502, 503, 504)


def session_with_retry(
    status_forcelist: Collection[int] = ARM_RETRY_STATUSES,
    total: int = 3,
    backoff_factor: float = 1,
) -> requests.Session:
    """Create a requests session with retry logic.

    :param status_forcelist: HTTP statuses to retry
    :param total: maximum number of retries
    :param backoff_factor: exponential backoff factor in seconds
    :return: configured requests Session
    """
    session = requests.Session()
    retry = urllib3.util.retry.Retry(
        total=total,
        backoff_factor=backoff_factor,
        status_forcelist=status_forcelist,
        allowed_methods=False,
    )
    adapter = requests.adapters.HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session
