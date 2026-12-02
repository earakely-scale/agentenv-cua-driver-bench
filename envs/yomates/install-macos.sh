#!/bin/sh
# Node, from the tarball the install downloaded and checked, in node/ beside the driver, and yomates-hands made
# runnable, as the session user, with the quarantine a download may carry removed.
set -eu
mkdir -p node
tar -xJf node.tar.xz -C node --strip-components=1
rm -f node.tar.xz
chmod +x bin/yomates-hands
xattr -dr com.apple.quarantine bin node || true
