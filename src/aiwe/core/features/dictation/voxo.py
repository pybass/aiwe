from dataclasses import dataclass


@dataclass(frozen=True)
class Voxo:
    """Where the voxo of the app answers: on the same server or on another machine."""

    url: str  # its address with no path, such as http://127.0.0.1:7711 or https://voxo.example.com
    token: str  # what `voxo token` prints there; every request carries it
