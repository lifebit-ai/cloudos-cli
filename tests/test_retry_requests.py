"""Tests for the retry strategy of the requests wrappers."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

import pytest
import requests

from cloudos_cli.utils.requests import (
    retry_requests_delete,
    retry_requests_get,
    retry_requests_put,
)

RETRIED_WRAPPERS = [retry_requests_get, retry_requests_put, retry_requests_delete]


@pytest.fixture
def rate_limited_server():
    """Serve the queued (status, headers) responses, then 200s."""
    queued = []
    received = []

    class Handler(BaseHTTPRequestHandler):
        def _reply(self):
            received.append(self.command)
            status, headers = queued.pop(0) if queued else (200, {})
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_PUT = do_DELETE = _reply

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", queued, received
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.fixture
def sleeps():
    """Record the delays between retries without waiting for them."""
    with mock.patch("urllib3.util.retry.time.sleep") as sleep:
        yield lambda: [call.args[0] for call in sleep.call_args_list]


@pytest.mark.parametrize("wrapper", RETRIED_WRAPPERS)
def test_waits_longer_between_each_retry(wrapper, rate_limited_server, sleeps):
    url, queued, received = rate_limited_server
    queued.extend([(429, {})] * 5)

    response = wrapper(url)

    assert response.status_code == 200
    assert len(received) == 6
    assert sleeps() == [4, 8, 16, 32]


def test_retry_after_header_takes_precedence(rate_limited_server, sleeps):
    url, queued, _ = rate_limited_server
    queued.append((429, {"Retry-After": "7"}))

    assert retry_requests_get(url).status_code == 200
    assert sleeps() == [7]


def test_still_fails_when_the_rate_limit_persists(rate_limited_server, sleeps):
    url, queued, received = rate_limited_server
    queued.extend([(429, {})] * 6)

    with pytest.raises(requests.exceptions.RetryError):
        retry_requests_get(url)
    assert len(received) == 6
