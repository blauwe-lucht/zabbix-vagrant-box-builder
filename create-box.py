#!/usr/bin/env python3
"""
Zabbix Multi-Provider Box Builder

Creates VirtualBox and VMware Workstation Vagrant boxes from official Zabbix OVAs.
Handles download caching, box creation, testing, and upload to Vagrant Cloud.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Optional
from urllib.request import urlopen, urlretrieve

# ANSI color codes for output
class Colors:
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    BLUE = '\033[94m'
    BOLD = '\033[1m'
    RESET = '\033[0m'

def log(message: str, color: str = Colors.GREEN):
    """Print colored log message"""
    print(f"{color}[INFO]{Colors.RESET} {message}")

def warn(message: str):
    """Print warning message"""
    print(f"{Colors.YELLOW}[WARN]{Colors.RESET} {message}")

def error(message: str):
    """Print error message and exit"""
    print(f"{Colors.RED}[ERROR]{Colors.RESET} {message}")
    sys.exit(1)

def run_command(cmd: list[str], cwd: Optional[Path] = None, capture_output: bool = False) -> subprocess.CompletedProcess[str]:
    """Run command with proper error handling"""
    log(f"Running: {' '.join(cmd)}")
    try:
        result = subprocess.run(
            cmd, 
            cwd=cwd, 
            check=True, 
            capture_output=capture_output, 
            text=True
        )
        return result
    except subprocess.CalledProcessError as e:
        error_msg = f"Command failed: {' '.join(cmd)}"
        if capture_output:
            error_msg += f"\nStdout: {e.stdout}\nStderr: {e.stderr}"
        error(error_msg)
        raise
    except FileNotFoundError:
        error(f"Command not found: {cmd[0]}")
        raise

def check_dependencies():
    """Check if all required tools are available"""
    log("Checking dependencies...")
    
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
    
    # Check vagrant plugins
    result = run_command(['vagrant', 'plugin', 'list'], capture_output=True)
    plugins = result.stdout
    
    required_plugins = ['vagrant-vmware-desktop']
    for plugin in required_plugins:
        if plugin in plugins:
            log(f"  ✅ {plugin} plugin found")
        else:
            error(f"  ❌ {plugin} plugin not found. Install with: vagrant plugin install {plugin}")

class ZabbixBoxBuilder:
    def __init__(self, version: str, box_name: str, work_dir: Path, test_only: bool = False):
        self.version = version
        self.box_name = box_name
        self.work_dir = work_dir
        self.test_only = test_only
        
        # Derive major.minor version for URL
        version_parts = version.split('.')
        self.major_minor = f"{version_parts[0]}.{version_parts[1]}"
        
        self.ova_url = f"https://cdn.zabbix.com/zabbix/appliances/stable/{self.major_minor}/{version}/zabbix_appliance-{version}-ovf.tar.gz"
        self.ova_archive_path = work_dir / f"zabbix_appliance-{version}-ovf.tar.gz"
        self.ovf_dir = work_dir / f"zabbix_appliance-{version}-ovf"
        self.ovf_path = self.ovf_dir / f"zabbix_appliance-{version}.ovf"
        
        # Box output paths
        self.vbox_box_path = work_dir / f"zabbix-{version}-virtualbox.box"
        self.vmware_box_path = work_dir / f"zabbix-{version}-vmware.box"
        
        # Cache for downloaded OVF path
        self._downloaded_ovf_path: Optional[Path] = None
    
    def get_file_size(self, path: Path) -> int:
        """Get file size in bytes"""
        return path.stat().st_size if path.exists() else 0
    
    def download_ovf(self) -> Path:
        """Download and extract OVF from tar.gz archive if not already present"""
        # Return cached path if already downloaded
        if self._downloaded_ovf_path and self._downloaded_ovf_path.exists():
            log(f"📦 Using cached OVF: {self._downloaded_ovf_path.name}")
            return self._downloaded_ovf_path
        
        # Check if OVF directory already exists with files
        if self.ovf_dir.exists():
            ovf_files = list(self.ovf_dir.rglob('*.ovf'))
            if ovf_files:
                log(f"📦 Found existing OVF: {ovf_files[0].name}")
                self._downloaded_ovf_path = ovf_files[0]
                return ovf_files[0]
            else:
                log("📂 OVF directory exists but empty, removing...")
                shutil.rmtree(self.ovf_dir)
        
        # Check if archive already exists
        if self.ova_archive_path.exists():
            archive_size = self.get_file_size(self.ova_archive_path)
            log(f"📦 Archive already exists ({archive_size // (1024*1024)} MB), extracting...")
        else:
            log(f"📥 Downloading Zabbix appliance archive from {self.ova_url}")
            
            try:
                # Check if URL exists first
                with urlopen(self.ova_url) as response:
                    total_size = int(response.headers.get('content-length', 0))
                    log(f"Archive size: {total_size // (1024*1024)} MB")
                
                # Download the tar.gz archive
                urlretrieve(self.ova_url, self.ova_archive_path)
                
                archive_size = self.get_file_size(self.ova_archive_path)
                log(f"✅ Archive downloaded successfully ({archive_size // (1024*1024)} MB)")
                
            except Exception as e:
                # Clean up on failure
                if self.ova_archive_path.exists():
                    self.ova_archive_path.unlink()
                error(f"Failed to download archive: {e}")
                raise
        
        try:
            # Extract OVF from the archive
            log("📂 Extracting OVF from archive...")
            with tarfile.open(self.ova_archive_path, 'r:gz') as tar:
                # Extract all files to the OVF directory
                tar.extractall(path=self.ovf_dir)
            
            # Find the OVF file in the extracted directory
            ovf_files = list(self.ovf_dir.rglob('*.ovf'))
            if not ovf_files:
                error("No OVF file found in the downloaded archive")
            
            # Use the first OVF file found and cache it
            actual_ovf_path = ovf_files[0]
            log(f"Found OVF file: {actual_ovf_path.name}")
            self._downloaded_ovf_path = actual_ovf_path
            
            return actual_ovf_path
            
        except Exception as e:
            # Clean up extracted files on failure, but keep the archive
            if self.ovf_dir.exists():
                shutil.rmtree(self.ovf_dir)
            self._downloaded_ovf_path = None
            error(f"Failed to extract OVF: {e}")
            raise
    
    def create_virtualbox_box(self) -> Path:
        """Create VirtualBox Vagrant box from OVA"""
        if self.vbox_box_path.exists():
            log("📦 VirtualBox box already exists, skipping creation")
            return self.vbox_box_path
        
        log("🔧 Creating VirtualBox box...")
        
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            vbox_dir = temp_path / "virtualbox"
            vbox_dir.mkdir()
            
            # Import OVF to VirtualBox
            vm_name = f"zabbix-temp-{os.getpid()}"
            log(f"Importing OVF to VirtualBox as '{vm_name}'...")
            
            try:
                # Use the actual OVF path returned from download
                ovf_path = self.download_ovf()
                run_command([
                    'VBoxManage', 'import', str(ovf_path),
                    '--vsys', '0', '--vmname', vm_name
                ])
                
                
                # Configure VM for Vagrant before export
                log("Configuring VM for Vagrant...")
                self._setup_vagrant_user(vm_name)
                
                # Export as OVF for Vagrant
                log("Exporting VM as OVF...")
                run_command([
                    'VBoxManage', 'export', vm_name,
                    '--output', str(vbox_dir / 'box.ovf'),
                    '--options', 'manifest'
                ], cwd=vbox_dir)
                
                # Create Vagrant metadata
                self._create_vagrant_files(vbox_dir, 'virtualbox')
                
                # Package the box
                log("Packaging VirtualBox box...")
                with tarfile.open(self.vbox_box_path, 'w:gz') as tar:
                    for file_path in vbox_dir.rglob('*'):
                        if file_path.is_file():
                            tar.add(file_path, arcname=file_path.relative_to(vbox_dir))
                
                log("✅ VirtualBox box created")
                
            finally:
                # Clean up VirtualBox VM
                try:
                    run_command(['VBoxManage', 'unregistervm', vm_name, '--delete'])
                except:
                    pass  # VM might not exist if import failed
        
        return self.vbox_box_path
    
    def create_vmware_box(self) -> Path:
        """Create VMware Workstation Vagrant box"""
        if self.vmware_box_path.exists():
            log("📦 VMware box already exists, skipping creation")
            return self.vmware_box_path
        
        log("🔧 Creating VMware box...")
        
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            vmware_dir = temp_path / "vmware"
            vmware_dir.mkdir()
            
            # First create VirtualBox version to get the VMDK
            vbox_temp_dir = temp_path / "vbox_temp"
            vbox_temp_dir.mkdir()
            
            vm_name = f"zabbix-vmware-temp-{os.getpid()}"
            
            try:
                # Import and immediately export to get VMDK
                ovf_path = self.download_ovf()
                run_command([
                    'VBoxManage', 'import', str(ovf_path),
                    '--vsys', '0', '--vmname', vm_name
                ])
                
                
                # Configure VM for Vagrant before export
                log("Configuring VM for Vagrant...")
                self._setup_vagrant_user(vm_name)
                
                run_command([
                    'VBoxManage', 'export', vm_name,
                    '--output', str(vbox_temp_dir / 'temp.ovf')
                ], cwd=vbox_temp_dir)
                
                # Find and copy the VMDK
                vmdk_files = list(vbox_temp_dir.glob('*.vmdk'))
                if not vmdk_files:
                    error("No VMDK file found in exported OVF")
                
                # Copy VMDK to VMware directory
                shutil.copy2(vmdk_files[0], vmware_dir / 'box-disk001.vmdk')
                
                # Create VMX file
                self._create_vmx_file(vmware_dir)
                
                # Create Vagrant metadata
                self._create_vagrant_files(vmware_dir, 'vmware_workstation')
                
                # Package the box
                log("Packaging VMware box...")
                with tarfile.open(self.vmware_box_path, 'w:gz') as tar:
                    for file_path in vmware_dir.rglob('*'):
                        if file_path.is_file():
                            tar.add(file_path, arcname=file_path.relative_to(vmware_dir))
                
                log("✅ VMware box created")
                
            finally:
                # Clean up VirtualBox VM
                try:
                    run_command(['VBoxManage', 'unregistervm', vm_name, '--delete'])
                except:
                    pass
        
        return self.vmware_box_path
    
    def _create_vmx_file(self, vmware_dir: Path):
        """Create VMware VMX configuration file"""
        vmx_content = """#!/usr/bin/vmware
config.version = "8"
virtualHW.version = "19"
memSize = "2048"
numvcpus = "2"
displayName = "Zabbix Server"
guestOS = "rhel8-64"

# Hard Disk
scsi0.present = "TRUE"
scsi0.virtualDev = "lsilogic"
scsi0:0.present = "TRUE"
scsi0:0.fileName = "box-disk001.vmdk"
scsi0:0.deviceType = "scsi-hardDisk"

# Network
ethernet0.present = "TRUE"
ethernet0.networkName = "NAT"
ethernet0.virtualDev = "e1000"
ethernet0.addressType = "generated"

# Settings
vmci0.present = "TRUE"
hpet0.present = "TRUE"
floppy0.present = "FALSE"
sound.present = "FALSE"
usb.present = "TRUE"
"""
        (vmware_dir / 'box.vmx').write_text(vmx_content.strip())
    
    def _setup_vagrant_user(self, vm_name: str):
        """Setup vagrant user and SSH keys via SSH connection"""
        import random
        
        # Use random high port to avoid conflicts
        ssh_port = random.randint(50000, 60000)
        log(f"Using SSH port {ssh_port}")
        
        # Configure port forwarding for SSH
        log("Setting up SSH port forwarding...")
        run_command([
            'VBoxManage', 'modifyvm', vm_name,
            '--natpf1', f'ssh,tcp,,{ssh_port},,22'
        ])
        
        log("Starting VM for configuration...")
        run_command(['VBoxManage', 'startvm', vm_name, '--type', 'headless'])
        
        # Wait for SSH to become available
        self._wait_for_ssh_connection(ssh_port)
        
        # Create setup script
        setup_script = '''#!/bin/bash
set -e

echo "=== Setting up Vagrant user ==="
# Create vagrant user
useradd -m -s /bin/bash vagrant || echo "User vagrant already exists"
echo "vagrant:vagrant" | chpasswd

# Add vagrant to sudo group
usermod -aG wheel vagrant 2>/dev/null || usermod -aG sudo vagrant 2>/dev/null || echo "Adding to admin groups failed, continuing..."

# Setup sudo without password
echo "vagrant ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/vagrant
chmod 440 /etc/sudoers.d/vagrant

echo "=== Setting up SSH ==="
# Create .ssh directory
mkdir -p /home/vagrant/.ssh
chmod 700 /home/vagrant/.ssh

# Add Vagrant insecure public key
cat << 'EOF' > /home/vagrant/.ssh/authorized_keys
ssh-rsa AAAAB3NzaC1yc2EAAAABIwAAAQEA6NF8iallvQVp22WDkTkyrtvp9eWW6A8YVr+kz4TjGYe7gHzIw+niNltGEFHzD8+v1I2YJ6oXevct1YeS0o9HZyN1Q9qgCgzUFtdOKLv6IedplqoPkcmF0aYet2PkEDo3MlTBckFXPITAMzF8dJSIFo9D8HfdOV0IAdx4O7PtixWKn5y2hMNG0zQPyUecp4pzC6kivAIhyfHilFR61RGL+GPXQ2MWZWFYbAGjyiYJnAmCP3NOTd0jMZEnDkbUvxhMmBYSdETk1rRgm+R4LOzFUGaHqHDLKLX+FIPKcF96hrucXzcWyLbIbEgE98OHlnVYCzRdK8jlqm8tehUc9c9WhQ== vagrant insecure public key
EOF

chmod 600 /home/vagrant/.ssh/authorized_keys
chown -R vagrant:vagrant /home/vagrant/.ssh

echo "=== Configuring SSH daemon ==="
# Configure SSH for faster login
sed -i 's/#UseDNS yes/UseDNS no/' /etc/ssh/sshd_config
sed -i 's/GSSAPIAuthentication yes/GSSAPIAuthentication no/' /etc/ssh/sshd_config

# Restart SSH
systemctl restart sshd || service ssh restart || service sshd restart

echo "=== Installing VirtualBox Guest Additions dependencies ==="
yum update -y || apt-get update -y || echo "Package manager update failed, continuing..."
yum install -y kernel-devel gcc make perl || apt-get install -y build-essential dkms linux-headers-$(uname -r) || echo "Guest additions dependencies install failed, continuing..."

echo "=== Cleaning up ==="
# Clean package cache
yum clean all 2>/dev/null || apt-get clean 2>/dev/null || echo "Package cleanup failed, continuing..."

# Zero out free space for compression
dd if=/dev/zero of=/EMPTY bs=1M count=100 2>/dev/null || echo "Zeroing completed"
rm -f /EMPTY

echo "=== Vagrant setup completed ==="
'''
        
        # Write script to temp file
        script_path = self.work_dir / "setup_vagrant.sh"
        script_path.write_text(setup_script)
        
        try:
            # Copy script to VM and execute via SSH
            log("Copying setup script to VM...")
            run_command([
                'sshpass', '-p', 'zabbix',
                'scp', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                '-o', 'PreferredAuthentications=password', '-o', 'PubkeyAuthentication=no',
                '-P', str(ssh_port), str(script_path), 'root@127.0.0.1:/tmp/setup_vagrant.sh'
            ])
            
            log("Executing setup script in VM...")
            run_command([
                'sshpass', '-p', 'zabbix',
                'ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                '-o', 'PreferredAuthentications=password', '-o', 'PubkeyAuthentication=no',
                '-p', str(ssh_port), 'root@127.0.0.1',
                'chmod +x /tmp/setup_vagrant.sh && /tmp/setup_vagrant.sh'
            ])
            
        finally:
            # Stop the VM
            log("Stopping VM...")
            run_command(['VBoxManage', 'controlvm', vm_name, 'poweroff'])
            self._wait_for_vm_shutdown(vm_name)
            
            # Clean up script
            if script_path.exists():
                script_path.unlink()
    
    def _wait_for_vm_boot(self, vm_name: str, max_attempts: int = 40, delay: int = 5):
        """Wait for VM to boot and show login prompt"""
        import time
        
        log(f"Waiting for VM to boot and show login prompt...")
        
        for attempt in range(max_attempts):
            try:
                # Check VM state - make sure it's running first
                state_result = subprocess.run([
                    'VBoxManage', 'showvminfo', vm_name, '--machinereadable'
                ], capture_output=True, text=True, timeout=5)
                
                if state_result.returncode == 0 and 'VMState="running"' in state_result.stdout:
                    # VM is running, wait a bit more for boot to complete
                    if attempt > 10:  # At least 50 seconds
                        log(f"VM is running, assuming boot completed after {attempt * delay} seconds")
                        # Send a few Enter keys to make sure we get to a prompt
                        for _ in range(3):
                            run_command([
                                'VBoxManage', 'controlvm', vm_name, 'keyboardputscancode',
                                '1c', '9c'  # Enter key
                            ])
                            time.sleep(1)
                        return
                
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
                pass
            
            if attempt < max_attempts - 1:
                log(f"Boot check {attempt + 1}/{max_attempts}, waiting {delay}s...")
            
            time.sleep(delay)
        
        warn("VM boot detection timed out, proceeding anyway...")
        # Send a few Enter keys anyway to try to get to a prompt
        for _ in range(3):
            try:
                run_command([
                    'VBoxManage', 'controlvm', vm_name, 'keyboardputscancode',
                    '1c', '9c'  # Enter key
                ])
                time.sleep(1)
            except:
                pass
    
    def _send_console_command(self, vm_name: str, command: str):
        """Send command to VM console"""
        log(f"Console command: {command[:50]}{'...' if len(command) > 50 else ''}")
        
        # Send the command followed by Enter
        for char in command:
            scancodes = self._char_to_scancode(char)
            cmd = ['VBoxManage', 'controlvm', vm_name, 'keyboardputscancode'] + scancodes
            run_command(cmd)
        
        # Send Enter key (press and release)
        run_command([
            'VBoxManage', 'controlvm', vm_name, 'keyboardputscancode',
            '1c', '9c'
        ])
    
    def _char_to_scancode(self, char: str) -> list[str]:
        """Convert character to VirtualBox scancode list"""
        # Basic ASCII to scancode mapping - each key needs press and release codes
        scancodes = {
            'a': ['1e', '9e'], 'b': ['30', 'b0'], 'c': ['2e', 'ae'], 'd': ['20', 'a0'], 'e': ['12', '92'],
            'f': ['21', 'a1'], 'g': ['22', 'a2'], 'h': ['23', 'a3'], 'i': ['17', '97'], 'j': ['24', 'a4'],
            'k': ['25', 'a5'], 'l': ['26', 'a6'], 'm': ['32', 'b2'], 'n': ['31', 'b1'], 'o': ['18', '98'],
            'p': ['19', '99'], 'q': ['10', '90'], 'r': ['13', '93'], 's': ['1f', '9f'], 't': ['14', '94'],
            'u': ['16', '96'], 'v': ['2f', 'af'], 'w': ['11', '91'], 'x': ['2d', 'ad'], 'y': ['15', '95'],
            'z': ['2c', 'ac'], '0': ['0b', '8b'], '1': ['02', '82'], '2': ['03', '83'], '3': ['04', '84'],
            '4': ['05', '85'], '5': ['06', '86'], '6': ['07', '87'], '7': ['08', '88'], '8': ['09', '89'],
            '9': ['0a', '8a'], ' ': ['39', 'b9'], '.': ['34', 'b4'], '/': ['35', 'b5'], '-': ['0c', '8c'],
            '=': ['0d', '8d'], '[': ['1a', '9a'], ']': ['1b', '9b'], ';': ['27', 'a7'], "'": ['28', 'a8'],
            '\\': ['2b', 'ab'], ',': ['33', 'b3'], 
            # Special characters requiring Shift
            '"': ['2a', '28', 'a8', 'aa'], ':': ['2a', '27', 'a7', 'aa'],
            '|': ['2a', '2b', 'ab', 'aa'], '(': ['2a', '0a', '8a', 'aa'], ')': ['2a', '0b', '8b', 'aa'],
            '<': ['2a', '33', 'b3', 'aa'], '>': ['2a', '34', 'b4', 'aa'], '?': ['2a', '35', 'b5', 'aa'],
            '@': ['2a', '03', '83', 'aa'], '#': ['2a', '04', '84', 'aa'], '$': ['2a', '05', '85', 'aa'],
            '%': ['2a', '06', '86', 'aa'], '^': ['2a', '07', '87', 'aa'], '&': ['2a', '08', '88', 'aa'],
            '*': ['2a', '09', '89', 'aa'], '_': ['2a', '0c', '8c', 'aa'], '+': ['2a', '0d', '8d', 'aa']
        }
        
        return scancodes.get(char.lower(), ['39', 'b9'])  # Default to space if char not found
    
    def _wait_for_ssh_connection(self, ssh_port: int, max_attempts: int = 30, delay: int = 5):
        """Wait for SSH connection to become available"""
        import time
        
        log(f"Waiting for SSH connection on port {ssh_port} (max {max_attempts * delay} seconds)...")
        
        for attempt in range(max_attempts):
            try:
                # Try to connect via SSH with a quick command
                result = subprocess.run([
                    'sshpass', '-p', 'zabbix',
                    'ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                    '-o', 'ConnectTimeout=5', '-o', 'PreferredAuthentications=password',
                    '-o', 'PubkeyAuthentication=no', '-o', 'PasswordAuthentication=yes',
                    '-p', str(ssh_port), 'root@127.0.0.1',
                    'echo "SSH connection successful"'
                ], capture_output=True, timeout=15, text=True)
                
                if result.returncode == 0:
                    log(f"✅ SSH connection established after {attempt * delay + delay} seconds")
                    return
                else:
                    log(f"SSH attempt {attempt + 1} failed (exit code {result.returncode})")
                    if result.stderr:
                        log(f"SSH error: {result.stderr[:100]}")
                    
            except subprocess.TimeoutExpired:
                log(f"SSH attempt {attempt + 1} timed out")
            except subprocess.CalledProcessError as e:
                log(f"SSH attempt {attempt + 1} failed with error: {e}")
            
            if attempt < max_attempts - 1:
                log(f"Retrying SSH connection in {delay} seconds...")
                time.sleep(delay)
        
        error(f"Failed to establish SSH connection on port {ssh_port} after {max_attempts * delay} seconds")
    
    def _wait_for_vm_shutdown(self, vm_name: str, max_attempts: int = 20, delay: int = 2):
        """Wait for VM to completely shut down"""
        import time
        
        log("Waiting for VM to shutdown...")
        
        for attempt in range(max_attempts):
            try:
                # Check VM state
                result = subprocess.run([
                    'VBoxManage', 'showvminfo', vm_name, '--machinereadable'
                ], capture_output=True, text=True)
                
                if result.returncode == 0:
                    # Look for VMState="poweroff" in output
                    if 'VMState="poweroff"' in result.stdout:
                        log(f"✅ VM shutdown completed after {attempt * delay + delay} seconds")
                        return
                
            except subprocess.CalledProcessError:
                pass
            
            if attempt < max_attempts - 1:
                time.sleep(delay)
        
        warn(f"VM may not have fully shutdown after {max_attempts * delay} seconds, continuing...")
    
    def _create_vagrant_files(self, box_dir: Path, provider: str):
        """Create Vagrant metadata and Vagrantfile"""
        
        # metadata.json
        metadata = {"provider": provider}
        (box_dir / 'metadata.json').write_text(json.dumps(metadata, indent=2))
        
        # Vagrantfile
        vagrantfile_content = '''Vagrant.configure("2") do |config|
  config.vm.guest = :linux
  config.vm.communicator = :ssh
  config.vm.boot_timeout = 300
  
  config.vm.provider "''' + provider.split('_')[0] + '''" do |provider|
    provider.memory = 2048
    provider.cpus = 2
    provider.gui = false
''' + ('    provider.linked_clone = false' if 'vmware' in provider else '') + '''
  end
end
'''
        (box_dir / 'Vagrantfile').write_text(vagrantfile_content)
    
    def test_box(self, box_path: Path, provider: str) -> bool:
        """Test a Vagrant box by booting it"""
        log(f"🧪 Testing {provider} box...")
        
        with tempfile.TemporaryDirectory() as test_dir:
            test_path = Path(test_dir)
            box_name = f"test-zabbix-{provider}"
            
            try:
                # Add box
                run_command(['vagrant', 'box', 'add', box_name, str(box_path), '--provider', provider])
                
                # Create test Vagrantfile
                vagrantfile = f'Vagrant.configure("2") {{ |config| config.vm.box = "{box_name}" }}'
                (test_path / 'Vagrantfile').write_text(vagrantfile)
                
                # Test boot
                run_command(['vagrant', 'up', '--provider', provider], cwd=test_path)
                
                # Quick SSH test
                result = run_command(['vagrant', 'ssh', '-c', 'echo "Box test successful"'], 
                                   cwd=test_path, capture_output=True)
                
                if 'Box test successful' not in result.stdout:
                    warn(f"{provider} box SSH test failed")
                    return False
                
                # Destroy test VM
                run_command(['vagrant', 'destroy', '-f'], cwd=test_path)
                
                log(f"✅ {provider} box test passed")
                return True
                
            except Exception as e:
                warn(f"{provider} box test failed: {e}")
                return False
            finally:
                # Clean up test box
                try:
                    run_command(['vagrant', 'box', 'remove', box_name, '--provider', provider])
                except:
                    pass
    
    def upload_to_vagrant_cloud(self):
        """Upload boxes to Vagrant Cloud"""
        if self.test_only:
            log("🚫 Test-only mode, skipping upload")
            return
        
        log("☁️  Uploading to Vagrant Cloud...")
        
        version_name = f"{self.version}-multi"
        
        # Create version
        log(f"Creating version {version_name}...")
        try:
            run_command(['vagrant', 'cloud', 'version', 'create', self.box_name, version_name])
        except:
            warn(f"Version {version_name} might already exist, continuing...")
        
        # Upload VirtualBox provider
        log("Uploading VirtualBox provider...")
        run_command([
            'vagrant', 'cloud', 'provider', 'upload',
            self.box_name, 'virtualbox', version_name, 'amd64',
            str(self.vbox_box_path)
        ])
        
        # Upload VMware provider
        log("Uploading VMware provider...")
        run_command([
            'vagrant', 'cloud', 'provider', 'upload',
            self.box_name, 'vmware_workstation', version_name, 'amd64',
            str(self.vmware_box_path)
        ])
        
        # Ask about release
        response = input(f"{Colors.BLUE}Release version {version_name}? (y/N): {Colors.RESET}")
        if response.lower() in ('y', 'yes'):
            run_command(['vagrant', 'cloud', 'version', 'release', self.box_name, version_name])
            log(f"✅ Version {version_name} released!")
        else:
            log(f"📦 Version {version_name} uploaded but not released")
            log(f"Release manually with: vagrant cloud version release {self.box_name} {version_name}")
    
    def build(self):
        """Main build process"""
        log(f"🚀 Building Zabbix {self.version} multi-provider box")
        log(f"Working directory: {self.work_dir}")
        
        # Ensure work directory exists
        self.work_dir.mkdir(parents=True, exist_ok=True)
        
        # Download OVF
        self.download_ovf()
        
        # Create both box types
        vbox_path = self.create_virtualbox_box()
        vmware_path = self.create_vmware_box()
        
        # Test boxes
        vbox_ok = self.test_box(vbox_path, 'virtualbox')
        vmware_ok = self.test_box(vmware_path, 'vmware_workstation')
        
        if not vbox_ok or not vmware_ok:
            error("Box testing failed!")
        
        log("✅ All boxes created and tested successfully!")
        log(f"VirtualBox box: {vbox_path}")
        log(f"VMware box: {vmware_path}")
        
        # Upload if requested
        if not self.test_only:
            response = input(f"{Colors.BLUE}Upload to Vagrant Cloud? (y/N): {Colors.RESET}")
            if response.lower() in ('y', 'yes'):
                self.upload_to_vagrant_cloud()

def main():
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
    
    log(f"🔧 Zabbix Multi-Provider Box Builder")
    log(f"Version: {args.version}")
    log(f"Box name: {args.box_name}")
    
    # Check dependencies first
    check_dependencies()
    
    # Build boxes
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

if __name__ == '__main__':
    main()