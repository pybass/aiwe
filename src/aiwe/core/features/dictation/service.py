"""Dictation: a message said in place of typed. voxo, a speech-to-text service, turns the sound into text."""

import http.client
from urllib.parse import urlsplit

from pydantic import BaseModel, TypeAdapter

from aiwe.core.errors import InvalidOperationError
from aiwe.core.features.dictation.state import DictationState
from aiwe.core.service import Service


class DictationService(Service):
    """The client of the voxo the core was given: its address and its token. Without one no dictation can start.

    Nothing of a dictation is stored.
    """

    def get_state(self) -> DictationState:
        """Whether a dictation can start now: the address of voxo, its speech models, or why none can start."""
        url = None if self.core.voxo is None else self.core.voxo.url
        try:
            answer = self._request("GET", "/models", None, 5)
        except InvalidOperationError as e:
            return DictationState(url, [], str(e))
        models = [model.id for model in TypeAdapter(list[_Model]).validate_json(answer) if model.downloaded]
        if not models:
            return DictationState(url, [], "voxo has no speech model: run `voxo download parakeet-v3` there")
        return DictationState(url, models, None)

    def get_script(self) -> bytes:
        """The page script of voxo, a JavaScript module: it sends the sound of the microphone to the server of the page.

        The errors of `dictate`.
        """
        return self._request("GET", "/voxo.js", None, 5)

    def dictate(self, query: str, sound: bytes) -> bytes:
        """Pass a request of the page script to voxo, and give the answer as it is: JSON, the text *sound* changed.

        *query* is the query string the script sent, and *sound* the body: a piece of the sound of one dictation.
        InvalidOperationError, with the reason for the user, when voxo is not set, does not answer, or refuses the
        request.
        """
        # The first piece of a dictation loads its model, which takes seconds.
        return self._request("POST", f"/dictations?{query}", sound, 60)

    def _request(self, method: str, path: str, body: bytes | None, timeout: float) -> bytes:
        """The body of voxo's answer to one request, sent with the token; *timeout* is in seconds. The errors of `dictate`."""
        voxo = self.core.voxo
        if voxo is None:
            raise InvalidOperationError("voxo is not set: write the table `voxo` in `config.toml`")
        address = urlsplit(voxo.url)
        # http.client, not urllib: it ignores HTTP_PROXY, which would send a local request elsewhere.
        connection_type = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(address.netloc, timeout=timeout)
        try:
            # Without the type voxo reads the sound as JSON.
            headers = {"Authorization": f"Bearer {voxo.token}", "Content-Type": "application/octet-stream"}
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            answer = response.read()
        except (OSError, http.client.HTTPException) as e:
            raise InvalidOperationError(f"voxo does not answer at {voxo.url}") from e
        finally:
            connection.close()
        if response.status != 200:
            raise InvalidOperationError(f"voxo answered {response.status}: {answer.decode(errors='replace')}")
        return answer


class _Model(BaseModel):
    """A speech model, as voxo lists it."""

    id: str
    downloaded: bool  # only then a dictation can use the model
