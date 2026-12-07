#!/usr/bin/env python3
"""
WakaTime MCP server and CLI.
Exposes WakaTime projects, branch summaries and heartbeats as MCP tools.
"""

import base64
import requests
import json
import sys
from datetime import datetime
from typing import Optional, Dict, List, Any
from pathlib import Path
from rich.console import Console
from rich.table import Table
import click
import io

# When running as MCP server, disable all console output to avoid filling Claude's context
# Claude Desktop captures stderr output and includes it in the conversation
_is_mcp_mode = len(sys.argv) > 1 and sys.argv[1] == 'mcp'
console = Console(file=io.StringIO() if _is_mcp_mode else sys.stdout, quiet=_is_mcp_mode)

# MCP Server support (optional)
MCP_AVAILABLE = False
try:
    from mcp.server.mcpserver import MCPServer
    MCP_AVAILABLE = True
except ImportError:
    pass


class WakaClient:
    """Wrapper for WakaTime API calls"""

    def __init__(self, api_key: str, base_url: str = "https://wakatime.com/api/v1/"):
        self.api_key = api_key
        self.base_url = base_url.rstrip('/') + '/'
        self.session = requests.Session()
        encoded = base64.b64encode(api_key.encode()).decode()
        self.session.headers.update({
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'Authorization': f'Basic {encoded}',
        })

    def _request(self, method: str, endpoint: str, **kwargs) -> Dict:
        """Make API request with error handling."""
        url = f"{self.base_url}{endpoint.lstrip('/')}"

        try:
            response = self.session.request(method, url, **kwargs)

            remaining = response.headers.get('X-Ratelimit-Remaining')
            limit = response.headers.get('X-Ratelimit-Limit')
            decay = response.headers.get('X-Ratelimit-Decay-Period')

            if remaining:
                try:
                    remaining_values = [int(x.strip()) for x in remaining.split(',')]
                    if min(remaining_values) < 5:
                        console.print(f"[yellow]⚠ Rate limit: {remaining}/{limit} remaining (resets in {decay}s)[/yellow]")
                except ValueError:
                    pass

            response.raise_for_status()
            return response.json()

        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 429:
                retry_after = e.response.headers.get('Retry-After', '60')
                console.print(f"[red]Rate limit exceeded! Must wait {retry_after}s[/red]")
                e.retry_after = int(retry_after)
            else:
                console.print(f"[red]API Error: {e}[/red]")
                if hasattr(e.response, 'text'):
                    console.print(f"[red]Response: {e.response.text}[/red]")
            raise
        except requests.exceptions.RequestException as e:
            console.print(f"[red]Request failed: {e}[/red]")
            raise


    def get_projects(self) -> List[Dict]:
        """List all projects"""
        endpoint = "users/current/projects"

        response = self._request('GET', endpoint)
        return response.get('data', [])


    def get_durations(self, date: Optional[str] = None, project: Optional[str] = None) -> List[Dict]:
        """List time entries within date range"""
        endpoint = "users/current/durations"

        if date:
            # Convert dates to ISO format
            dt = datetime.strptime(date, '%Y-%m-%d')
            endpoint += f'?date="{dt}"&project="{project}"'

        if project:
            if date:
                endpoint += f'&project="{project}"'
            else:
                endpoint += f'?project="{project}"'

        response = self._request('GET', endpoint)
        return response.get('data', [])

    def get_heartbeats(self, date: str) -> List[Dict]:
        """Fetch all heartbeats for a given day (YYYY-MM-DD)."""
        return self._request('GET', 'users/current/heartbeats', params={'date': date}).get('data', [])

    def get_summaries(
        self,
        start: str,
        end: str,
        project: Optional[str] = None,
        branches: Optional[str] = None,
        timezone: Optional[str] = None,
    ) -> Dict:
        """Fetch coding summaries for a date range, optionally filtered by project/branch."""
        params: Dict[str, str] = {'start': start, 'end': end}
        if project:
            params['project'] = project
        if branches:
            params['branches'] = branches
        if timezone:
            params['timezone'] = timezone
        return self._request('GET', 'users/current/summaries', params=params)


def load_config() -> Dict:
    """Load configuration from ~/.mcp-config/waka/ and ~/.mcp-auth/waka/

    Expected auth.json fields:
        api_key
    """
    config_dir = Path.home() / '.mcp-config' / 'waka'
    auth_dir = Path.home() / '.mcp-auth' / 'waka'

    config = {
        'timezone': 'America/Chicago'
    }

    config_path = config_dir / 'config.json'
    if config_path.exists():
        with open(config_path, 'r') as f:
            config.update(json.load(f))

    auth_path = auth_dir / 'auth.json'
    if auth_path.exists():
        with open(auth_path, 'r') as f:
            auth_data = json.load(f)
            config['api_key'] = auth_data.get('api_key')
    else:
        console.print(f"[yellow]Warning: Auth file not found at {auth_path}[/yellow]")

    return config


def _client_from_config(config: Dict) -> WakaClient:
    """Build a WakaClient from loaded config, raising if credentials are missing."""
    api_key = config.get('api_key')
    if not api_key:
        raise ValueError("'api_key' not found in ~/.mcp-auth/waka/auth.json")
    return WakaClient(api_key=api_key)


@click.group()
def cli():
    """Waka Time Automation Tool"""
    pass


@cli.command()
def list_projects():
    """List all user projects"""
    config = load_config()
    client = _client_from_config(config)
    projects = client.get_projects()

    table = Table(title="Waka Projects")
    table.add_column("ID", style="cyan")
    table.add_column("Name", style="white")
    table.add_column("Repository", style="magenta")
    table.add_column("URL", style="green")
    table.add_column("Last Heartbeat At", style="green")

    for project in projects:
        table.add_row(
            str(project['id']),
            project.get('name', ''),
            project.get('repository', ''),
            project.get('url', ''),
            project.get('last_heartbeat_at', '')
        )

    console.print(table)


# MCP Server Implementation
if MCP_AVAILABLE:
    mcp = MCPServer("Waka MCP")

    @mcp.tool()
    def list_waka_projects(include_inactive: bool = False) -> List[Dict[str, Any]]:
        """
        List projects with essential details only
        """
        config = load_config()
        client = _client_from_config(config)
        projects = client.get_projects()

        # Return essential fields for filtering/querying while removing noise
        # Keep: identification, status, billing fields
        # Remove: UI fields (color), internal IDs (workflow_id, budget_id), arrays (users, managers), timestamps
        return [{
            'id': p.get('id'),
            'name': p.get('name'),
            'repository': p.get('repository'),
            'url': p.get('url'),
            'last_heartbeat_at': p.get('last_heartbeat_at')
        } for p in projects]


    @mcp.tool()
    def get_branch_summary(
        start: str,
        end: str,
        project: str,
        branches: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get a summary of hours spent on a project, optionally filtered by branch(es).

        Args:
            start: Start date (YYYY-MM-DD)
            end: End date (YYYY-MM-DD)
            project: Project name (required — branch data is only returned when a project is specified)
            branches: Optional comma-separated list of branch names to filter by

        Returns:
            Cumulative total, daily average, and per-day breakdown with branch details
        """
        config = load_config()
        client = _client_from_config(config)
        timezone = config.get('timezone')

        raw = client.get_summaries(start=start, end=end, project=project, branches=branches, timezone=timezone)

        days = []
        for day in raw.get('data', []):
            days.append({
                'date': day.get('range', {}).get('date'),
                'total_seconds': day.get('grand_total', {}).get('total_seconds', 0),
                'text': day.get('grand_total', {}).get('text', ''),
                'branches': [
                    {
                        'name': b.get('name'),
                        'total_seconds': b.get('total_seconds', 0),
                        'text': b.get('text', ''),
                        'hours': b.get('hours', 0),
                        'minutes': b.get('minutes', 0),
                    }
                    for b in day.get('branches', [])
                ],
            })

        cumulative = raw.get('cumulative_total', {})
        daily_avg = raw.get('daily_average', {})

        return {
            'project': project,
            'branches_filter': branches,
            'start': start,
            'end': end,
            'cumulative_total': {
                'seconds': cumulative.get('seconds', 0),
                'text': cumulative.get('text', ''),
                'digital': cumulative.get('digital', ''),
            },
            'daily_average': {
                'seconds': daily_avg.get('seconds', 0),
                'text': daily_avg.get('text', ''),
                'days_minus_holidays': daily_avg.get('days_minus_holidays', 0),
            },
            'days': days,
        }


    @mcp.tool()
    def get_heartbeats(date: str) -> List[Dict[str, Any]]:
        """
        Get all heartbeats for a given day, showing a timeline of files and branches worked on.

        Args:
            date: Date in YYYY-MM-DD format (returns 12am–11:59pm in the user's configured timezone)

        Returns:
            List of heartbeats with entity (file path), project, branch, language, and time
        """
        config = load_config()
        client = _client_from_config(config)
        heartbeats = client.get_heartbeats(date)

        return [{
            'time': h.get('time'),
            'entity': h.get('entity'),
            'type': h.get('type'),
            'project': h.get('project'),
            'branch': h.get('branch'),
            'language': h.get('language'),
            'is_write': h.get('is_write'),
        } for h in heartbeats]


def run_mcp_server():
    """Run as MCP server"""
    if not MCP_AVAILABLE:
        console.print("[red]Error: mcp not installed. Install with: pip install 'mcp>=2.3,<3'[/red]")
        sys.exit(1)

    # Don't print to stdout - interferes with MCP JSON-RPC protocol
    mcp.run()


if __name__ == '__main__':
    # Check if running as MCP server
    if len(sys.argv) > 1 and sys.argv[1] == 'mcp':
        run_mcp_server()
    else:
        cli()
