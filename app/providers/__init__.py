from .. import config
from .gemini import GeminiProvider
from .local import LocalProvider
from .openai_compat import OpenAICompatProvider

_REGISTRY = {
    "gemini": GeminiProvider,
    "local": LocalProvider,
}


def build_chain(order=None):
    """Cadena de proveedores configurados, en el orden de GL_PROVIDERS. 'local' siempre al final.
    Cualquier nombre que no sea gemini/local es un proveedor compatible con OpenAI configurado
    con variables con ese prefijo (openai_compat → OPENAI_COMPAT_*, groq → GROQ_*, etc.)."""
    order = order or config.PROVIDER_ORDER
    chain = []
    for name in order:
        if name == "local":
            continue
        cls = _REGISTRY.get(name)
        p = cls() if cls else OpenAICompatProvider(name)
        if p.available():
            chain.append(p)
    chain.append(LocalProvider())
    return chain
