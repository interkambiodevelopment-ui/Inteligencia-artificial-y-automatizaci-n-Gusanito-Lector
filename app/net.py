"""Peticiones HTTP con límite de tiempo TOTAL.

El timeout de requests cuenta el tiempo entre fragmentos de la respuesta, no el total:
un servidor saturado que responde a cuentagotas puede dejar una petición colgada
varios minutos. Aquí la petición corre en un hilo aparte y, si no termina a tiempo,
se abandona (el hilo termina solo cuando el servidor cierre o venza su propio timeout).
"""
import threading

import requests


def post_with_deadline(url: str, seconds: float, **kwargs) -> requests.Response:
    """Como requests.post, pero lanza requests.Timeout si la respuesta completa tarda más de `seconds`."""
    kwargs.setdefault("timeout", (min(8, seconds), seconds))
    resultado: dict = {}

    def trabajo():
        try:
            resultado["r"] = requests.post(url, **kwargs)
        except Exception as e:  # se relanza en el hilo principal
            resultado["e"] = e

    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    hilo.join(seconds)
    if hilo.is_alive():
        raise requests.Timeout(f"sin respuesta completa tras {seconds:g} s")
    if "e" in resultado:
        raise resultado["e"]
    return resultado["r"]
