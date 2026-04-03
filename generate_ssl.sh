#!/usr/bin/env bash
set -e
IP=$(ip route get 1 | awk '{print $7; exit}')
openssl req -x509 -newkey rsa:4096 -sha256 -days 3650 -nodes \
  -keyout local.key -out local.crt \
  -subj "/CN=$IP" \
  -addext "subjectAltName=IP:$IP"
echo "Issued cert for $IP"

