"""Google model-provider plugin: registers the ``gemini`` (API key) profile.

The profile is registered directly from ``__init__.py`` (not from a submodule) because
``providers.bundled_profiles()`` re-executes only the package ``__init__.py`` on later passes while
submodules stay cached in ``sys.modules``. Transport modules stay lazy (never imported here).
"""

from __future__ import annotations

from providers import register_provider

from .api_key import gemini

register_provider(gemini)
