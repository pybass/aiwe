"""Dictation: a message said in place of typed. voxo, a speech-to-text service, turns the sound into text."""

import http.client
from urllib.parse import urlsplit

from pydantic import BaseModel, TypeAdapter, ValidationError

from aiwe.core.config import Config
from aiwe.core.errors import InvalidOperationError
from aiwe.core.features.dictation.state import DictationState
from aiwe.core.features.dictation.voxo import Voxo
from aiwe.core.service import Service


class DictationService(Service):
    """The client of the voxo of the table `voxo` in `config.toml`. Without the table no dictation can start.

    Nothing of a dictation is stored.
    """

    def set_voxo(self, url: str, token: str) -> None:
        """Write *url* and *token* in the table `voxo` of `config.toml`, used from the next request on.

        Both empty remove the table, which turns dictation off. The spaces around each are dropped. InvalidOperationError
        when the file would not load: an address that is not `http` or `https` with a host and maybe a port, a token
        with a space or a letter outside ASCII, only one of the two given, or a file that is wrong already.
        """
        try:
            Config.save_service(self.core.data_dir, "voxo", url.strip(), token.strip())
        except ValueError as e:
            raise InvalidOperationError(str(e)) from e

    def get_state(self) -> DictationState:
        """Whether a dictation can start now: the address of voxo, its speech models, or why none can start."""
        try:
            voxo = self._find_voxo()
        except InvalidOperationError as e:
            return DictationState(None, [], str(e))
        if voxo is None:
            return DictationState(None, [], "voxo is not set: the admin sets it on the voxo page of Admin")
        try:
            listed = TypeAdapter(list[_Model]).validate_json(self._request(voxo, "GET", "/models", None, 5))
        except InvalidOperationError as e:
            return DictationState(voxo.url, [], str(e))
        except ValidationError:
            return DictationState(voxo.url, [], f"{voxo.url} gave no list of speech models: is voxo there?")
        models = [model.id for model in listed if model.downloaded]
        if not models:
            return DictationState(voxo.url, [], "voxo has no speech model: run `voxo download parakeet-v3` there")
        return DictationState(voxo.url, models, None)

    def get_script(self) -> bytes:
        """The page script of voxo, a JavaScript module: it sends the sound of the microphone to the server of the page.

        The errors of `dictate`.
        """
        return self._request(self._get_voxo(), "GET", "/voxo.js", None, 5)

    def dictate(self, query: str, sound: bytes) -> bytes:
        """Pass a request of the page script to voxo, and give the answer as it is: JSON, the text *sound* changed.

        *query* is the query string the script sent, and *sound* the body: a piece of the sound of one dictation.
        InvalidOperationError, with the reason for the user, when voxo is not set, does not answer, or refuses the
        request.
        """
        # The first piece of a dictation loads its model, which takes seconds.
        return self._request(self._get_voxo(), "POST", f"/dictations?{query}", sound, 60)

    def _find_voxo(self) -> Voxo | None:
        """The voxo of `config.toml`, read now; None while it is not set. InvalidOperationError when the file is wrong."""
        try:
            return Config.load(self.core.data_dir).voxo
        except ValueError as e:
            raise InvalidOperationError(str(e)) from e

    def _get_voxo(self) -> Voxo:
        """The voxo of `config.toml`, read now; InvalidOperationError while it is not set, and when the file is wrong."""
        voxo = self._find_voxo()
        if voxo is None:
            raise InvalidOperationError("voxo is not set: the admin sets it on the voxo page of Admin")
        return voxo

    @staticmethod
    def _request(voxo: Voxo, method: str, path: str, body: bytes | None, timeout: float) -> bytes:
        """The body of the answer of *voxo* to one request, sent with its token.

        *timeout* is in seconds, for each step of the connection. The errors of `dictate`.
        """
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
        if response.status == 401:
            raise InvalidOperationError("voxo refuses the token of aiwe: set the one `voxo token` prints there")
        if response.status != 200:
            raise InvalidOperationError(f"voxo answered {response.status}: {answer.decode(errors='replace')}")
        return answer


class _Model(BaseModel):
    """A speech model, as voxo lists it."""

    id: str
    downloaded: bool  # only then a dictation can use the model
