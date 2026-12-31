"""Request-scoped read-only MCP registry. Identity is never a tool argument."""
import json

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

NAMES = ("knowledge_search", "chapter_detail", "get_chapter_context", "lookup_error_code",
         "get_applicable_standard", "knowledge_health")


def registry(service):
    server = FastMCP("Optical knowledge")
    def read(function):
        return server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                                      openWorldHint=False))(function)

    @read
    def knowledge_search(query: str, manufacturer: str = "", device_model: str = "", firmware_version: str = "") -> dict:
        return service.search(query, manufacturer, device_model, firmware_version)

    @read
    def chapter_detail(chunk_id: str, version: str) -> dict:
        return service.detail(chunk_id, version)

    @read
    def get_chapter_context(query: str, manufacturer: str = "", device_model: str = "", firmware_version: str = "") -> dict:
        return service.search(query, manufacturer, device_model, firmware_version)

    @read
    def lookup_error_code(query: str, manufacturer: str = "", device_model: str = "", firmware_version: str = "") -> dict:
        return service.search(query, manufacturer, device_model, firmware_version)

    @read
    def get_applicable_standard(query: str, manufacturer: str = "", device_model: str = "", firmware_version: str = "") -> dict:
        return service.search(query, manufacturer, device_model, firmware_version, category="standard")

    @read
    def knowledge_health() -> dict:
        return service.health()

    return server


async def invoke(service, name: str, **kwargs):
    if name not in NAMES:
        raise PermissionError(name)
    reply = await registry(service).call_tool(name, kwargs)
    return reply if isinstance(reply, dict) else json.loads(reply[0].text)
