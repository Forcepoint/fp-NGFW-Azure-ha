"""
Tests for Azure IMDS metadata module.

Uses responses to mock HTTP, exercising the full
get_metadata -> HTTP path.
"""
import time

import pytest
import requests
import responses
import urllib3

import ha_script.azure as azure
from ha_script.azure.metadata import (
    METADATA_URL,
    RETRY_BACKOFF_FACTOR,
    RETRY_STATUSES,
    RETRY_TOTAL,
    get_instance_id,
    get_instance_metadata,
    get_vm_name,
    get_resource_group,
    get_subscription_id,
    get_identity_token,
)


INSTANCE_URL = f"{METADATA_URL}/instance"
TOKEN_URL = f"{METADATA_URL}/identity/oauth2/token"

VM_RESOURCE_ID = (
    "/subscriptions/00000000-0000-0000-0000-000000000000"
    "/resourceGroups/test-rg/providers/Microsoft.Compute"
    "/virtualMachines/test-vm"
)

INSTANCE_RESPONSE = {
    "compute": {
        "name": "test-vm",
        "resourceGroupName": "test-rg",
        "subscriptionId": "00000000-0000-0000-0000-000000000000",
        "resourceId": VM_RESOURCE_ID,
        "location": "eastus",
    },
    "network": {
        "interface": []
    }
}


@responses.activate
def test_get_instance_metadata():
    responses.add(responses.GET, INSTANCE_URL,
                  json=INSTANCE_RESPONSE, status=200)

    data = get_instance_metadata()
    assert data["compute"]["name"] == "test-vm"


@responses.activate
def test_get_vm_name():
    responses.add(responses.GET, INSTANCE_URL,
                  json=INSTANCE_RESPONSE, status=200)

    assert get_vm_name() == "test-vm"


@responses.activate
def test_get_resource_group():
    responses.add(responses.GET, INSTANCE_URL,
                  json=INSTANCE_RESPONSE, status=200)

    assert get_resource_group() == "test-rg"


@responses.activate
def test_get_subscription_id():
    responses.add(responses.GET, INSTANCE_URL,
                  json=INSTANCE_RESPONSE, status=200)

    assert get_subscription_id() == \
        "00000000-0000-0000-0000-000000000000"


@responses.activate
def test_get_identity_token():
    responses.add(responses.GET, TOKEN_URL,
                  json={
                      "access_token": "token-value",
                      "expires_on": "1700000000",
                  }, status=200)

    data = get_identity_token()
    assert data["access_token"] == "token-value"
    assert "resource=https" in responses.calls[0].request.url


@responses.activate
def test_get_instance_id_uses_imds_resource_id():
    """The ID reported by IMDS is used as-is."""
    responses.add(responses.GET, INSTANCE_URL,
                  json=INSTANCE_RESPONSE, status=200)

    assert get_instance_id() == VM_RESOURCE_ID


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record retry backoff sleeps instead of sleeping."""
    slept: list[float] = []
    monkeypatch.setattr(time, "sleep", slept.append)
    return slept


@pytest.mark.parametrize("status", [404, 410, 429, 500, 503])
@responses.activate
def test_get_identity_token_retries_transient(status, sleeps):
    responses.add(responses.GET, TOKEN_URL, status=status)
    responses.add(responses.GET, TOKEN_URL,
                  json={"access_token": "token-value"}, status=200)

    assert get_identity_token()["access_token"] == "token-value"
    assert len(responses.calls) == 2


@responses.activate
def test_get_instance_metadata_retries_gone(sleeps):
    for _ in range(3):
        responses.add(responses.GET, INSTANCE_URL, status=410)
    responses.add(responses.GET, INSTANCE_URL,
                  json=INSTANCE_RESPONSE, status=200)

    assert get_instance_metadata()["compute"]["name"] == "test-vm"
    assert len(responses.calls) == 4


@responses.activate
def test_get_instance_metadata_gone_exhausted(sleeps):
    responses.add(responses.GET, INSTANCE_URL, status=410)

    with pytest.raises(requests.exceptions.RetryError):
        get_instance_metadata()
    assert len(responses.calls) == RETRY_TOTAL + 1


def test_gone_retry_budget():
    """Backoff on 410 outlasts twice the 70 s window of IMDS."""
    session = azure.session_with_retry(
        RETRY_STATUSES, RETRY_TOTAL, RETRY_BACKOFF_FACTOR
    )
    retry = session.get_adapter(METADATA_URL).max_retries
    gone = urllib3.response.HTTPResponse(status=410)

    budget = 0.0
    for _ in range(RETRY_TOTAL):
        retry = retry.increment("GET", INSTANCE_URL, response=gone)
        budget += retry.get_backoff_time()
    assert budget > 2 * 70


@responses.activate
def test_get_instance_metadata_bad_request_not_retried(sleeps):
    responses.add(responses.GET, INSTANCE_URL, status=400)

    with pytest.raises(requests.exceptions.HTTPError):
        get_instance_metadata()
    assert len(responses.calls) == 1
