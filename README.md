# waka-mcp

MCP server (and small CLI) exposing your [WakaTime](https://wakatime.com) coding activity to Claude.

## Tools

- `list_waka_projects` — projects with repository and last heartbeat
- `get_branch_summary` — time per day/branch for a project and date range
- `get_heartbeats` — file/branch timeline for one day

## Setup

```bash
pip install -r requirements.txt
mkdir -p ~/.mcp-auth/waka ~/.mcp-config/waka
echo '{"api_key": "waka_..."}' > ~/.mcp-auth/waka/auth.json
echo '{"timezone": "Europe/Amsterdam"}' > ~/.mcp-config/waka/config.json   # optional, default America/Chicago
```

Get your API key at https://wakatime.com/settings/api-key.

## Claude Desktop

Add to `claude_desktop_config.json`:

```json
"wakatime": {
  "command": "python3",
  "args": ["/path/to/waka-mcp/waka_time.py", "mcp"]
}
```

## CLI

```bash
python3 waka_time.py list-projects
```

## License

MIT — see [LICENSE](LICENSE).
