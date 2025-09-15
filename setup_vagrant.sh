#!/bin/bash
set -euxo pipefail

echo "=== Setting up Vagrant user and SSH configuration ==="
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

# Add Vagrant insecure public keys (both RSA and ED25519)
cat << 'EOF' > /home/vagrant/.ssh/authorized_keys
ssh-rsa AAAAB3NzaC1yc2EAAAABIwAAAQEA6NF8iallvQVp22WDkTkyrtvp9eWW6A8YVr+kz4TjGYe7gHzIw+niNltGEFHzD8+v1I2YJ6oXevct1YeS0o9HZyN1Q9qgCgzUFtdOKLv6IedplqoPkcmF0aYet2PkEDo3MlTBckFXPITAMzF8dJSIFo9D8HfdOV0IAdx4O7PtixWKn5y2hMNG0zQPyUecp4pzC6kivAIhyfHilFR61RGL+GPXQ2MWZWFYbAGjyiYJnAmCP3NOTd0jMZEnDkbUvxhMmBYSdETk1rRgm+R4LOzFUGaHqHDLKLX+FIPKcF96hrucXzcWyLbIbEgE98OHlnVYCzRdK8jlqm8tehUc9c9WhQ== vagrant insecure public key
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIN1YdxBpNlzxDqfJyw/QKow1F+wvG9hXGoqiysfJOn5Y vagrant insecure public key
EOF

chmod 600 /home/vagrant/.ssh/authorized_keys
chown -R vagrant:vagrant /home/vagrant/.ssh

echo "=== Configuring SSH daemon ==="
# Configure SSH for faster login and proper key authentication
sed -i 's/#UseDNS yes/UseDNS no/' /etc/ssh/sshd_config
sed -i 's/GSSAPIAuthentication yes/GSSAPIAuthentication no/' /etc/ssh/sshd_config
sed -i 's/#PubkeyAuthentication yes/PubkeyAuthentication yes/' /etc/ssh/sshd_config
sed -i 's/#AuthorizedKeysFile/AuthorizedKeysFile/' /etc/ssh/sshd_config
sed -i 's/PasswordAuthentication no/PasswordAuthentication yes/' /etc/ssh/sshd_config

# Restart SSH
systemctl restart sshd || service ssh restart || service sshd restart

echo "=== Installing VMware Tools ==="
# Install open-vm-tools for VMware compatibility
if command -v vmware-toolbox-cmd >/dev/null 2>&1; then
    echo "VMware Tools already installed"
else
    echo "Installing open-vm-tools..."
    yum install -y open-vm-tools || echo "VMware Tools installation failed, continuing..."
    systemctl enable vmtoolsd 2>/dev/null || echo "Failed to enable vmtoolsd"
    systemctl start vmtoolsd 2>/dev/null || echo "Failed to start vmtoolsd"
fi

echo "=== Cleaning up ==="
# Clean package cache
yum clean all 2>/dev/null || apt-get clean 2>/dev/null || echo "Package cleanup failed, continuing..."

# Zero out free space for compression
dd if=/dev/zero of=/EMPTY bs=1M count=100 2>/dev/null || echo "Zeroing completed"
rm -f /EMPTY

echo "=== Vagrant setup completed ==="
