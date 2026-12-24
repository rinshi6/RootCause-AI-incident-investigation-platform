#!/usr/bin/env bash
# Install Docker Engine and Compose in Ubuntu (WSL) from Docker's apt repository.
# Follows https://docs.docker.com/engine/install/ubuntu/. Safe to run again.
# Usage from PowerShell: wsl -d Ubuntu-24.04 -u root bash infra/wsl/install-docker.sh
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
# Finish any earlier install that was interrupted.
dpkg --configure -a
apt-get update -qq
apt-get install -y -qq ca-certificates curl

install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
  > /etc/apt/sources.list.d/docker.list

apt-get update -qq
apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin
systemctl enable --now docker
docker version --format 'Docker Engine {{.Server.Version}}'
docker compose version
