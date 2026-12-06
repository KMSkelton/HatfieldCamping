#!/bin/bash
# Run on the server from /home/developer/hatfieldcamping after pulling or copying new code.
set -e
cd /home/developer/hatfieldcamping
/home/developer/.local/bin/uv sync
sudo systemctl restart hatfieldcamping
echo "Deployed."
