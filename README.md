# Zabbix Vagrant Box Builder

Automatically creates multi-provider Vagrant boxes (VirtualBox and VMware) from official Zabbix OVA appliances.

## Features

- 🚀 **Multi-provider support**: Creates both VirtualBox and VMware Workstation boxes
- 📦 **Automated download**: Fetches official Zabbix OVAs from CDN
- ⚡ **Efficient build process**: Configures VM once, exports to both formats
- 🔒 **Vagrant-ready**: Pre-configured with SSH keys and sudo access
- 🧪 **Built-in testing**: Validates boxes before completion
- ☁️ **Cloud upload**: Optional upload to Vagrant Cloud

## Prerequisites

### Required Tools

- **Python 3.8+**
- **VirtualBox** with VBoxManage
- **VMware Workstation** with vmrun
- **Vagrant** with vagrant-vmware-desktop plugin
- **sshpass** for SSH automation

### Installation

```bash
# Install Vagrant VMware plugin
vagrant plugin install vagrant-vmware-desktop

# Install sshpass (Ubuntu/Debian)
sudo apt-get install sshpass

# Install sshpass (RHEL/CentOS/Rocky)
sudo yum install sshpass
```

## Usage

### Basic Usage

```bash
# Create boxes for Zabbix 7.4.2
./create-box.py 7.4.2

# Create boxes with custom box name
./create-box.py 7.4.2 --box-name myuser/zabbix-server
```

### Command Line Options

```txt
positional arguments:
  version              Zabbix version (e.g., 7.4.2)

optional arguments:
  --box-name BOX_NAME  Box name for metadata (default: blauwelucht/zabbix-server)
  --work-dir WORK_DIR  Working directory for downloads and builds (default: ~/zabbix-boxes)
```

## How It Works

1. **Download OVA**: Fetches official Zabbix appliance from `cdn.zabbix.com`
2. **Import & Configure**: Imports OVA to VirtualBox and configures for Vagrant
3. **Setup Vagrant User**: Creates vagrant user with SSH keys and sudo access
4. **Install VMware Tools**: Installs open-vm-tools for VMware compatibility
5. **Export Formats**: Exports VirtualBox box and creates VMware-compatible version
6. **Package Boxes**: Creates `.box` files with proper Vagrant metadata
7. **Test Boxes**: Validates both boxes boot and accept SSH connections

## Publishing Boxes

After the tool completes, you'll have two box files in your work directory (default: `~/zabbix-boxes/`):

- `zabbix-{version}-virtualbox.box`
- `zabbix-{version}-vmware.box`

### Manual Upload to Vagrant Cloud

To publish these boxes to Vagrant Cloud, use the following commands:

```bash
# Login to HCP
hcp auth login

# Set your Vagrant Cloud token
export VAGRANT_CLOUD_TOKEN="$(hcp auth print-access-token)"

# Create version
vagrant cloud version create {your-username}/zabbix-server {version}

# Create and upload providers
vagrant cloud provider create {your-username}/zabbix-server virtualbox {version}
vagrant cloud provider upload {your-username}/zabbix-server virtualbox {version} amd64 ~/zabbix-boxes/zabbix-{version}-virtualbox.box

vagrant cloud provider create {your-username}/zabbix-server vmware_workstation {version}
vagrant cloud provider upload {your-username}/zabbix-server vmware_workstation {version} amd64 ~/zabbix-boxes/zabbix-{version}-vmware.box

# Release the version
vagrant cloud version release {your-username}/zabbix-server {version}
```

### Example for Zabbix 7.4.2

```bash
hcp auth login
export VAGRANT_CLOUD_TOKEN="$(hcp auth print-access-token)"
vagrant cloud version create myuser/zabbix-server 7.4.2
vagrant cloud provider create myuser/zabbix-server virtualbox 7.4.2
vagrant cloud provider upload myuser/zabbix-server virtualbox 7.4.2 amd64 ~/zabbix-boxes/zabbix-7.4.2-virtualbox.box
vagrant cloud provider create myuser/zabbix-server vmware_workstation 7.4.2
vagrant cloud provider upload myuser/zabbix-server vmware_workstation 7.4.2 amd64 ~/zabbix-boxes/zabbix-7.4.2-vmware.box
vagrant cloud version release myuser/zabbix-server 7.4.2
```

### Alternative: Web Interface

You can also upload boxes manually through the Vagrant Cloud web interface at [https://portal.cloud.hashicorp.com/services/vagrant/registries](https://portal.cloud.hashicorp.com/services/vagrant/registries).

### Local Testing

To test boxes locally without publishing:

```bash
# Add box locally
vagrant box add test-zabbix ~/zabbix-boxes/zabbix-7.4.2-virtualbox.box --provider virtualbox

# Create test Vagrantfile
echo 'Vagrant.configure("2") { |config| config.vm.box = "test-zabbix" }' > Vagrantfile

# Test
vagrant up
vagrant ssh
vagrant destroy -f
vagrant box remove test-zabbix
```

## Generated Boxes

The tool creates two Vagrant boxes:

- `zabbix-{version}-virtualbox.box` - For VirtualBox provider
- `zabbix-{version}-vmware.box` - For VMware Workstation provider

### Box Specifications

- **OS**: Alma Linux (from Zabbix OVA)
- **Memory**: 4GB RAM
- **CPU**: 4 cores
- **Disk**: ~10GB (from original OVA)
- **User**: `vagrant` with passwordless sudo
- **SSH**: Pre-configured with Vagrant insecure keys
- **Services**: Zabbix Server, Web UI, Database (from original OVA)

## Configuration Files

### setup_vagrant.sh

Configures the VM for Vagrant compatibility:

- Creates vagrant user with proper SSH access
- Configures passwordless sudo
- Optimizes SSH daemon settings
- Performs basic cleanup

### template.vmx

VMware configuration template with:

- Proper PCIe bridge configuration
- Hardware specifications (CPU, memory)
- Network adapter setup
- SCSI controller configuration

## Debugging

### VS Code Integration

Use the provided `.vscode/launch.json` for debugging:

1. Open in VS Code
2. Set breakpoints as needed
3. Press F5 to start debugging
4. Select "Create Zabbix Box - Test Only"

### Manual VM Inspection

During build, VMs are named: `zabbix-box-builder-{version}-{pid}`
During testing, boxes are named: `test-zabbix-{version}-{provider}`

### Log Output

The script provides detailed logging with colored output:

- 🚀 Build progress
- 📦 Download status
- 🔧 VM operations
- ✅ Success indicators
- ⚠️ Warnings and errors

## Troubleshooting

### Common Issues

#### SSH Connection Failures

```txt
[ERROR] Failed to establish SSH connection
```

- Ensure VM has fully booted (may take 2-3 minutes)
- Check if Zabbix OVA password has changed from default

#### VMware PCIe Slot Errors

```txt
No PCIe slot available for Ethernet0
```

- Update `template.vmx` with proper PCIe bridge configuration
- Ensure VMware Workstation supports virtualHW.version

#### Guest Additions Errors

```txt
unknown filesystem type 'vboxsf'
```

- This is expected and handled by disabling shared folders
- Boxes work normally without Guest Additions

### File Locations

- **Work directory**: `~/zabbix-boxes/` (configurable)
- **Downloads**: `{work-dir}/zabbix_appliance-{version}-ovf.tar.gz`
- **Boxes**: `{work-dir}/zabbix-{version}-{provider}.box`
- **Logs**: Console output with colored status indicators

## Supported Versions

This tool works with official Zabbix appliances that:

- Are available as OVA format on `cdn.zabbix.com`
- Use default credentials (root/zabbix)
- Are based on Alma Linux

Tested with Zabbix versions: 7.0.x, 7.4.x

## Contributing

When contributing:

1. Test with both VirtualBox and VMware providers
2. Verify boxes work with `vagrant up` and `vagrant ssh`
3. Follow the existing code style (minimal comments, self-documenting code)
4. Update this README for any new features

## License

MIT License - See LICENSE file for details

## Acknowledgments

- Zabbix SIA for providing official OVA appliances
- HashiCorp for Vagrant and Vagrant Cloud
- VirtualBox and VMware teams for virtualization platforms
