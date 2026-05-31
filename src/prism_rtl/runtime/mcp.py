from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import Field

from prism_rtl.ir.base import PrismBaseModel


class MCPResourceIR(PrismBaseModel):
    server: str = "default"
    uri: str
    name: str
    description: str = ""
    mime_type: str = "text/plain"
    content: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class MCPResourceRegistry:
    def __init__(self, resources: Iterable[MCPResourceIR] | None = None) -> None:
        self._resources: dict[tuple[str, str], MCPResourceIR] = {}
        for resource in resources or []:
            self.register(resource)

    def register(self, resource: MCPResourceIR) -> None:
        key = (resource.server, resource.uri)
        if key in self._resources:
            raise ValueError(f"duplicate MCP resource: {resource.server}:{resource.uri}")
        self._resources[key] = resource

    def list(self, *, server: str | None = None) -> list[MCPResourceIR]:
        resources = [
            resource
            for resource in self._resources.values()
            if server is None or resource.server == server
        ]
        return sorted(resources, key=lambda resource: (resource.server, resource.uri))

    def read(self, uri: str, *, server: str | None = None) -> MCPResourceIR:
        if server is not None:
            return self._require((server, uri))
        matches = [resource for resource in self._resources.values() if resource.uri == uri]
        if not matches:
            raise KeyError(f"unknown MCP resource uri: {uri}")
        if len(matches) > 1:
            servers = ", ".join(sorted(resource.server for resource in matches))
            raise ValueError(f"ambiguous MCP resource uri across servers {servers}: {uri}")
        return matches[0]

    def _require(self, key: tuple[str, str]) -> MCPResourceIR:
        try:
            return self._resources[key]
        except KeyError as exc:
            server, uri = key
            raise KeyError(f"unknown MCP resource: {server}:{uri}") from exc
