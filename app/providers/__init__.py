from .. import config
from .gemini import GeminiProvider
from .local import LocalProvider
from .openai_compat import OpenAICompatProvider

_REGISTRY = {
    "gemini": GeminiProvider,
    "openai_compat": OpenAICompatProvider,
    "local": LocalProvider,
}


def build_chain(order=None):
    """Cadena de proveedores configurados, en orden. 'local' siempre al final."""
    order = order or config.PROVIDER_ORDER
    chain = []
    for name in order:
        cls = _REGISTRY.get(name)
        if not cls:
            continue
        p = cls()
        if p.available() and name != "local":
            chain.append(p)
    chain.append(LocalProvider())
    return chain
