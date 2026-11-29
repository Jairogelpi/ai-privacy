# Copyright 2026 jairogelpi
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0).

"""Client of any AI provider with the chat API of OpenAI."""

import requests


class LlmError(Exception):
    """The provider did not give an answer."""


def complete(url, messages, *, model, api_key, timeout):
    """Return the answer of the provider to a conversation."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        response = requests.post(
            f"{url.rstrip('/')}/chat/completions",
            json={"model": model, "messages": messages, "temperature": 0},
            headers=headers,
            timeout=timeout,
            allow_redirects=False,
        )
    except requests.RequestException as err:
        # Not the message, which could include the URL or the key.
        raise LlmError(type(err).__name__) from err
    if response.status_code != requests.codes.ok:
        raise LlmError(f"HTTP {response.status_code}")
    try:
        answer = response.json()["choices"][0]["message"]["content"]
    except (ValueError, LookupError, TypeError) as err:
        raise LlmError("unexpected answer") from err
    if not isinstance(answer, str) or not answer.strip():
        raise LlmError("empty answer")
    return answer.strip()
