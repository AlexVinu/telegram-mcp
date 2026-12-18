"""Generate local paths for this checkout, without changing global MCP settings."""
from pathlib import Path
import json

root = Path(__file__).resolve().parents[1]
server = {"type": "stdio", "command": str(root / ".venv/bin/python"),
          "args": [str(root / "src/server.py")]}
config = {"$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
          "mcpServers": {"telegram": server}}
(root / "mcp.json").write_text(json.dumps(config, indent=2) + "\n")
