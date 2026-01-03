#!/usr/bin/env python3
"""Orchestra Project Management CLI Tool.

Usage:
    orchestra-project list                          List all registered projects
    orchestra-project add <path> [OPTIONS]         Register a new project
    orchestra-project remove <name>                Unregister a project
    orchestra-project select <name>                Set active project
    orchestra-project active                       Show active project
    orchestra-project discover [PATHS...]          Discover Orchestra projects
    orchestra-project info <name>                  Show project details
    orchestra-project ports <name>                 Show project ports
    orchestra-project check <path>                 Check if path is an Orchestra project
    orchestra-project init [PATH]                  Initialize a new Orchestra project

Options for 'add':
    --name NAME         Project name (default: directory name)
    --opencode-port PORT   OpenCode port (default: 4096)
    --orchestrator-port PORT  Orchestrator port (default: 8000)
    --web-port PORT     Web UI port (default: 5173)
"""
import argparse
import json
import sys
from pathlib import Path
from datetime import datetime

try:
    from project_handler import ProjectHandler, ProjectConfig, ProjectRegistry
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from project_handler import ProjectHandler, ProjectConfig, ProjectRegistry


def print_json(data: dict) -> None:
    print(json.dumps(data, indent=2))


def cmd_list(handler: ProjectHandler) -> None:
    """List all registered projects."""
    projects = handler.list_projects()
    if not projects:
        print("No projects registered.")
        print("\nTo register a project:")
        print("  orchestra-project add /path/to/project")
        print("\nOr discover existing projects:")
        print("  orchestra-project discover")
        return

    print("Registered Projects:")
    print("-" * 60)
    for p in projects:
        active = " [ACTIVE]" if p["is_active"] else ""
        print(f"  {p['name']}{active}")
        print(f"    Path: {p['path']}")
        print(f"    Ports: opencode={p['opencode_port']}, orchestrator={p['orchestrator_port']}, web={p['web_port']}")
        if p.get("last_opened"):
            print(f"    Last opened: {p['last_opened']}")
        print()


def cmd_add(handler: ProjectHandler, args: argparse.Namespace) -> None:
    """Register a new project."""
    try:
        project = handler.register_project(
            path=args.path,
            name=args.name,
            opencode_port=args.opencode_port,
            orchestrator_port=args.orchestrator_port,
            web_port=args.web_port,
        )
        print(f"Registered project: {project.name}")
        print(f"  Path: {project.path}")
        print(f"  Ports: opencode={project.opencode_port}, orchestrator={project.orchestrator_port}, web={project.web_port}")
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_remove(handler: ProjectHandler, name: str) -> None:
    """Unregister a project."""
    if handler.unregister_project(name):
        print(f"Unregistered project: {name}")
    else:
        print(f"Project not found: {name}", file=sys.stderr)
        sys.exit(1)


def cmd_select(handler: ProjectHandler, name: str) -> None:
    """Set active project."""
    if handler.set_active_project(name):
        handler.update_last_opened(name)
        print(f"Active project set to: {name}")
    else:
        print(f"Project not found: {name}", file=sys.stderr)
        sys.exit(1)


def cmd_active(handler: ProjectHandler) -> None:
    """Show active project."""
    active = handler.get_active_project()
    if active:
        print(f"Active project: {active['name']}")
        print(f"  Path: {active['path']}")
        print(f"  Ports: opencode={active['opencode_port']}, orchestrator={active['orchestrator_port']}, web={active['web_port']}")
    else:
        print("No active project.")
        print("\nTo set an active project:")
        print("  orchestra-project select <project_name>")


def cmd_discover(handler: ProjectHandler, paths: list[str]) -> None:
    """Discover Orchestra projects in the given paths."""
    if not paths:
        paths = [str(Path.home()), "/workspace", "/Users"]

    discovered = handler.discover_projects(paths)
    if not discovered:
        print("No Orchestra projects found.")
        print(f"\nSearched paths: {', '.join(paths)}")
        return

    print("Discovered Projects:")
    print("-" * 60)
    for p in discovered:
        print(f"  {p['name']}: {p['path']}")
    print()
    print("To register a project:")
    print("  orchestra-project add <path>")


def cmd_info(handler: ProjectHandler, name: str) -> None:
    """Show project details."""
    projects = handler.list_projects()
    for p in projects:
        if p["name"] == name:
            print(f"Project: {p['name']}")
            print(f"  Path: {p['path']}")
            print(f"  Created: {p.get('created_at', 'unknown')}")
            print(f"  Last opened: {p.get('last_opened', 'never')}")
            print(f"  Ports:")
            print(f"    OpenCode: {p['opencode_port']}")
            print(f"    Orchestrator: {p['orchestrator_port']}")
            print(f"    Web UI: {p['web_port']}")
            return
    print(f"Project not found: {name}", file=sys.stderr)
    sys.exit(1)


def cmd_ports(handler: ProjectHandler, name: str) -> None:
    """Show project ports."""
    ports = handler.get_project_ports(name)
    if ports:
        print(f"{name}:")
        print(f"  opencode: {ports['opencode']}")
        print(f"  orchestrator: {ports['orchestrator']}")
        print(f"  web: {ports['web']}")
    else:
        print(f"Project not found: {name}", file=sys.stderr)
        sys.exit(1)


def cmd_check(handler: ProjectHandler, path: str) -> None:
    """Check if a path is an Orchestra project."""
    is_project = handler.is_orchestra_project(path)
    if is_project:
        print(f"{path}: Orchestra project")
    else:
        print(f"{path}: Not an Orchestra project")
        print("\nAn Orchestra project must have one of:")
        print("  - .orchestra/config file")
        print("  - .env file")


def cmd_init(path: str | None) -> None:
    """Initialize a new Orchestra project."""
    script_dir = Path(__file__).resolve().parent.parent
    init_script = script_dir / "init.sh"

    if not init_script.exists():
        print("Error: init.sh not found", file=sys.stderr)
        sys.exit(1)

    import subprocess
    cmd = [str(init_script)]
    if path:
        cmd.append(path)

    subprocess.run(cmd)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Orchestra Project Management CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--registry",
        help="Path to project registry file",
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    list_parser = subparsers.add_parser("list", help="List registered projects")
    list_parser.add_argument("--json", action="store_true", help="Output as JSON")

    add_parser = subparsers.add_parser("add", help="Register a new project")
    add_parser.add_argument("path", help="Path to the project")
    add_parser.add_argument("--name", help="Project name")
    add_parser.add_argument("--opencode-port", type=int, default=4096, help="OpenCode port")
    add_parser.add_argument("--orchestrator-port", type=int, default=8000, help="Orchestrator port")
    add_parser.add_argument("--web-port", type=int, default=5173, help="Web UI port")

    remove_parser = subparsers.add_parser("remove", help="Unregister a project")
    remove_parser.add_argument("name", help="Project name")

    select_parser = subparsers.add_parser("select", help="Set active project")
    select_parser.add_argument("name", help="Project name")

    active_parser = subparsers.add_parser("active", help="Show active project")

    discover_parser = subparsers.add_parser("discover", help="Discover Orchestra projects")
    discover_parser.add_argument("paths", nargs="*", help="Paths to search (default: home, /workspace, /Users)")

    info_parser = subparsers.add_parser("info", help="Show project details")
    info_parser.add_argument("name", help="Project name")

    ports_parser = subparsers.add_parser("ports", help="Show project ports")
    ports_parser.add_argument("name", help="Project name")

    check_parser = subparsers.add_parser("check", help="Check if path is an Orchestra project")
    check_parser.add_argument("path", help="Path to check")

    init_parser = subparsers.add_parser("init", help="Initialize a new Orchestra project")
    init_parser.add_argument("path", nargs="?", help="Project path (default: current directory)")

    args = parser.parse_args()

    handler = ProjectHandler(registry_path=args.registry)

    if args.command == "list":
        projects = handler.list_projects()
        if getattr(args, "json", False):
            print_json({"projects": projects})
        else:
            cmd_list(handler)
    elif args.command == "add":
        cmd_add(handler, args)
    elif args.command == "remove":
        cmd_remove(handler, args.name)
    elif args.command == "select":
        cmd_select(handler, args.name)
    elif args.command == "active":
        cmd_active(handler)
    elif args.command == "discover":
        cmd_discover(handler, args.paths)
    elif args.command == "info":
        cmd_info(handler, args.name)
    elif args.command == "ports":
        cmd_ports(handler, args.name)
    elif args.command == "check":
        cmd_check(handler, args.path)
    elif args.command == "init":
        cmd_init(args.path)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
