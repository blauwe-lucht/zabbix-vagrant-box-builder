#!/usr/bin/env python3
"""
Zabbix Multi-Provider Box Builder

Creates VirtualBox and VMware Workstation Vagrant boxes from official Zabbix OVAs.
Handles download caching, box creation, testing, and upload to Vagrant Cloud.
"""

import argparse
import subprocess
from pathlib import Path

from output import log, error
from commands import run_command
from zabbix_box_builder import ZabbixBoxBuilder

def main():
    args = parse_command_line_arguments()
    
    log(f"🔧 Zabbix Multi-Provider Box Builder")
    log(f"Version: {args.version}")
    log(f"Box name: {args.box_name}")
    
    check_dependencies()
    
    builder = ZabbixBoxBuilder(
        version=args.version,
        box_name=args.box_name,
        work_dir=args.work_dir,
        test_only=args.test_only
    )
    
    try:
        builder.build()
        log("🎉 Build completed successfully!")
    except KeyboardInterrupt:
        error("Build cancelled by user")
    except Exception as e:
        error(f"Build failed: {e}")

def parse_command_line_arguments():
    parser = argparse.ArgumentParser(
        description="Create multi-provider Zabbix Vagrant boxes from official OVAs"
    )
    parser.add_argument('version', help='Zabbix version (e.g., 7.0.10)')
    parser.add_argument(
        '--box-name', 
        default='blauwelucht/zabbix-server',
        help='Vagrant Cloud box name'
    )
    parser.add_argument(
        '--work-dir',
        type=Path,
        default=Path.home() / 'zabbix-boxes',
        help='Working directory for downloads and builds'
    )
    parser.add_argument(
        '--test-only',
        action='store_true',
        help='Only build and test locally, do not upload'
    )
    
    args = parser.parse_args()
    return args

def check_dependencies():
    log("Checking dependencies...")
    check_required_executables()
    check_required_vagrant_plugins()

def check_required_executables():
    tools = {
        'vagrant': ['vagrant', '--version'],
        'VBoxManage': ['VBoxManage', '--version'],
        'vmware': ['vmware', '--version'],
        'sshpass': ['sshpass', '-V'],
    }
    
    for tool_name, cmd in tools.items():
        try:
            subprocess.run(cmd, capture_output=True, check=True)
            log(f"  ✅ {tool_name} found")
        except (subprocess.CalledProcessError, FileNotFoundError):
            error(f"  ❌ {tool_name} not found or not working")

def check_required_vagrant_plugins():
    result = run_command(['vagrant', 'plugin', 'list'], capture_output=True)
    plugins = result.stdout
    
    required_plugins = ['vagrant-vmware-desktop']
    for plugin in required_plugins:
        if plugin in plugins:
            log(f"  ✅ {plugin} plugin found")
        else:
            error(f"  ❌ {plugin} plugin not found. Install with: vagrant plugin install {plugin}")

if __name__ == '__main__':
    main()
