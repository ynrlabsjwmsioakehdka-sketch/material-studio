"""接入层子包（``material_studio.integrations``）。"""

from .link_downloader import (
    PLATFORM_IDS,
    BridgeAdapter,
    adapter_id,
    bundle_to_parsed,
    describe_capabilities,
    install,
    parsed_to_bundle,
    platform_of,
)

__all__ = [
    "PLATFORM_IDS",
    "BridgeAdapter",
    "adapter_id",
    "bundle_to_parsed",
    "describe_capabilities",
    "install",
    "parsed_to_bundle",
    "platform_of",
]
