import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Optional
from urllib.request import urlopen, urlretrieve

from colors import Colors
from output import log, warn, error
from commands import run_command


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
        if cached_ovf_path := self._get_cached_ovf_path():
            return cached_ovf_path

        self._ensure_archive_downloaded()
        return self._extract_ovf_from_archive()

    def _get_cached_ovf_path(self) -> Optional[Path]:
        """Check for cached OVF file"""
        if self._downloaded_ovf_path and self._downloaded_ovf_path.exists():
            log(f"📦 Using cached OVF: {self._downloaded_ovf_path.name}")
            return self._downloaded_ovf_path

        if self.ovf_dir.exists():
            ovf_files = list(self.ovf_dir.rglob('*.ovf'))
            if ovf_files:
                log(f"📦 Found existing OVF: {ovf_files[0].name}")
                self._downloaded_ovf_path = ovf_files[0]
                return ovf_files[0]
            else:
                log("📂 OVF directory exists but empty, removing...")
                shutil.rmtree(self.ovf_dir)

        return None

    def _ensure_archive_downloaded(self):
        """Ensure the OVA archive is downloaded"""
        if self.ova_archive_path.exists():
            archive_size = self.get_file_size(self.ova_archive_path)
            log(f"📦 Archive already exists ({archive_size // (1024*1024)} MB)")
            return

        self._download_archive()

    def _download_archive(self):
        """Download the OVA archive from remote URL"""
        log(f"📥 Downloading Zabbix appliance archive from {self.ova_url}")

        try:
            with urlopen(self.ova_url) as response:
                total_size = int(response.headers.get('content-length', 0))
                log(f"Archive size: {total_size // (1024*1024)} MB")

            urlretrieve(self.ova_url, self.ova_archive_path)

            archive_size = self.get_file_size(self.ova_archive_path)
            log(f"✅ Archive downloaded successfully ({archive_size // (1024*1024)} MB)")

        except Exception as e:
            if self.ova_archive_path.exists():
                self.ova_archive_path.unlink()
            error(f"Failed to download archive: {e}")
            raise

    def _extract_ovf_from_archive(self) -> Path:
        """Extract OVF files from the downloaded archive"""
        try:
            log("📂 Extracting OVF from archive...")
            with tarfile.open(self.ova_archive_path, 'r:gz') as tar:
                tar.extractall(path=self.ovf_dir)

            ovf_files = list(self.ovf_dir.rglob('*.ovf'))
            if not ovf_files:
                error("No OVF file found in the downloaded archive")

            actual_ovf_path = ovf_files[0]
            log(f"Found OVF file: {actual_ovf_path.name}")
            self._downloaded_ovf_path = actual_ovf_path

            return actual_ovf_path

        except Exception as e:
            if self.ovf_dir.exists():
                shutil.rmtree(self.ovf_dir)
            self._downloaded_ovf_path = None
            error(f"Failed to extract OVF: {e}")
            raise

    def _create_vmx_file(self, vmware_dir: Path):
        vmx_template_file = Path(__file__).parent / "template.vmx"
        if not vmx_template_file.exists():
            error(f"VMX template not found: {vmx_template_file}")
        vmx_content = vmx_template_file.read_text()

        (vmware_dir / 'box.vmx').write_text(vmx_content.strip())

    def _setup_vagrant_user(self, vm_name: str):
        ssh_port = self._setup_ssh_port_forwarding(vm_name)

        log("Starting VM for configuration...")
        run_command(['VBoxManage', 'startvm', vm_name, '--type', 'headless'])

        # Wait for SSH to become available
        self._wait_for_ssh_connection(ssh_port)

        script_path = self._copy_setup_script_to_work_dir()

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
            self._graceful_shutdown(vm_name, ssh_port)

            # Clean up script
            if script_path.exists():
                script_path.unlink()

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

    def _wait_for_vm_shutdown(self, vm_name: str, max_attempts: int = 20, delay: int = 2) -> bool:
        """Wait for VM to completely shut down"""
        import time

        for attempt in range(max_attempts):
            try:
                # Check VM state
                result = subprocess.run([
                    'VBoxManage', 'showvminfo', vm_name, '--machinereadable'
                ], capture_output=True, text=True)

                if result.returncode == 0:
                    # Look for VMState="poweroff" in output
                    if 'VMState="poweroff"' in result.stdout:
                        return True

            except subprocess.CalledProcessError:
                pass

            if attempt < max_attempts - 1:
                time.sleep(delay)

        return False

    def _setup_ssh_port_forwarding(self, vm_name: str) -> int:
        import random

        ssh_port = random.randint(50000, 60000)
        log(f"Using SSH port {ssh_port}")

        log("Setting up SSH port forwarding...")
        run_command([
            'VBoxManage', 'modifyvm', vm_name,
            '--natpf1', f'ssh,tcp,,{ssh_port},,22'
        ])

        return ssh_port

    def _graceful_shutdown(self, vm_name: str, ssh_port: int):
        try:
            log("Sending shutdown command via SSH...")
            subprocess.run([
                'sshpass', '-p', 'zabbix',
                'ssh', '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
                '-o', 'ConnectTimeout=10', '-o', 'PreferredAuthentications=password',
                '-o', 'PubkeyAuthentication=no', '-p', str(ssh_port), 'root@127.0.0.1',
                'shutdown -h now'
            ], timeout=15, capture_output=True)

            log("Waiting for graceful shutdown...")
            if self._wait_for_vm_shutdown(vm_name, max_attempts=10, delay=1):
                log("✅ VM shutdown gracefully")
                return

        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            log("Graceful shutdown failed, forcing poweroff...")

        # Force poweroff as fallback
        log("Forcing VM poweroff...")
        try:
            run_command(['VBoxManage', 'controlvm', vm_name, 'poweroff'])
            self._wait_for_vm_shutdown(vm_name, max_attempts=10, delay=1)
        except:
            pass

    def _copy_setup_script_to_work_dir(self) -> Path:
        script_file = Path(__file__).parent / "setup_vagrant.sh"
        if not script_file.exists():
            error(f"Setup script not found: {script_file}")

        script_path = self.work_dir / "setup_vagrant.sh"
        script_path.write_text(script_file.read_text())
        return script_path

    def _create_vagrant_files(self, box_dir: Path, provider: str):

        # metadata.json
        metadata = {"provider": provider}
        (box_dir / 'metadata.json').write_text(json.dumps(metadata, indent=2))

        # Vagrantfile
        vagrantfile_content = '''Vagrant.configure("2") do |config|
  config.vm.guest = :redhat
  config.vm.communicator = :ssh
  config.vm.boot_timeout = 300

  # Disable shared folders since Guest Additions are not installed
  config.vm.synced_folder ".", "/vagrant", disabled: true

  config.vm.provider "''' + provider.split('_')[0] + '''" do |provider|
    provider.memory = 4096
    provider.cpus = 4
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
            box_name = f"test-zabbix-{self.version}-{provider}"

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

        version_name = f"{self.version}"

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

        # Create both box types efficiently
        vbox_path, vmware_path = self._create_all_boxes()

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

    def _create_all_boxes(self) -> tuple[Path, Path]:
        if self.vbox_box_path.exists() and self.vmware_box_path.exists():
            log("📦 All boxes already exist, skipping creation")
            return self.vbox_box_path, self.vmware_box_path

        log("🔧 Creating all boxes...")

        vm_name = f"zabbix-box-builder-{self.version}-{os.getpid()}"

        try:
            self._import_and_configure_builder_vm(vm_name)

            if not self.vbox_box_path.exists():
                self._export_virtualbox_box(vm_name)

            if not self.vmware_box_path.exists():
                self._export_vmware_box(vm_name)

        finally:
            self._cleanup_vm(vm_name)

        return self.vbox_box_path, self.vmware_box_path

    def _import_and_configure_builder_vm(self, vm_name: str):
        log("Importing OVF to VirtualBox...")
        ovf_path = self.download_ovf()
        run_command([
            'VBoxManage', 'import', str(ovf_path),
            '--vsys', '0', '--vmname', vm_name
        ])

        log("Configuring VM for Vagrant...")
        self._setup_vagrant_user(vm_name)

    def _export_virtualbox_box(self, vm_name: str):
        log("📦 Creating VirtualBox box...")

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            vbox_dir = temp_path / "virtualbox"
            vbox_dir.mkdir()

            log("Exporting VM as OVF...")
            run_command([
                'VBoxManage', 'export', vm_name,
                '--output', str(vbox_dir / 'box.ovf'),
                '--options', 'manifest'
            ], cwd=vbox_dir)

            self._create_vagrant_files(vbox_dir, 'virtualbox')

            log("Packaging VirtualBox box...")
            with tarfile.open(self.vbox_box_path, 'w:gz') as tar:
                for file_path in vbox_dir.rglob('*'):
                    if file_path.is_file():
                        tar.add(file_path, arcname=file_path.relative_to(vbox_dir))

            log("✅ VirtualBox box created")

    def _export_vmware_box(self, vm_name: str):
        log("📦 Creating VMware box...")

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            vmware_dir = temp_path / "vmware"
            vmware_dir.mkdir()

            vmdk_path = self._find_vm_disk(vm_name)
            shutil.copy2(vmdk_path, vmware_dir / 'box-disk001.vmdk')

            self._create_vmx_file(vmware_dir)
            self._create_vagrant_files(vmware_dir, 'vmware_workstation')

            log("Packaging VMware box...")
            with tarfile.open(self.vmware_box_path, 'w:gz') as tar:
                for file_path in vmware_dir.rglob('*'):
                    if file_path.is_file():
                        tar.add(file_path, arcname=file_path.relative_to(vmware_dir))

            log("✅ VMware box created")

    def _find_vm_disk(self, vm_name: str) -> Path:
        result = run_command([
            'VBoxManage', 'showvminfo', vm_name, '--machinereadable'
        ], capture_output=True)

        for line in result.stdout.splitlines():
            if line.startswith('"SATA Controller-0-0"='):
                vmdk_path_str = line.split('=', 1)[1].strip('"')
                vmdk_path = Path(vmdk_path_str)
                if vmdk_path.exists():
                    return vmdk_path

        error(f"Could not find VMDK file for VM {vm_name}")
        raise SystemExit  # This line never executes but satisfies type checker

    def _cleanup_vm(self, vm_name: str):
        try:
            run_command(['VBoxManage', 'unregistervm', vm_name, '--delete'])
        except:
            pass