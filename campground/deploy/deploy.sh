#!/bin/bash
# Run on the server from /home/developer/campground after pulling or copying new code.
set -e
cd /home/developer/campground
/home/developer/.local/bin/uv sync
sudo systemctl restart camp
echo "Deployed."
