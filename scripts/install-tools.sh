#!/bin/sh
# Install only the reviewed release binaries in a new, private directory.
set -eu
dest=${1:?provide a new tools directory}
case "$(uname -s)-$(uname -m)" in
    Darwin-arm64)
        uv_target=aarch64-apple-darwin
        uv_sha=9f29a3f22aff771cb5695eb5e3f77e359177e6d09ea0278b0aa3928ec6b63fb1
        scanner_target=darwin_arm64
        scanner_sha=b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5
        ;;
    Linux-x86_64)
        uv_target=x86_64-unknown-linux-gnu
        uv_sha=5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9
        scanner_target=linux_x64
        scanner_sha=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
        ;;
    *) echo "Install the documented tool versions manually." >&2; exit 1 ;;
esac

umask 077
mkdir "$dest"
cd "$dest"

download() {
    curl --proto '=https' --proto-redir '=https' -fsSL "https://github.com/$1" -o archive.tar.gz
    echo "$2  archive.tar.gz" | shasum -a 256 -c -
    tar -xzf archive.tar.gz "$3"
    rm archive.tar.gz
}

download "astral-sh/uv/releases/download/0.14.0/uv-$uv_target.tar.gz" "$uv_sha" "uv-$uv_target/uv"
mv "uv-$uv_target/uv" uv
rmdir "uv-$uv_target"
download "gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_$scanner_target.tar.gz" "$scanner_sha" gitleaks
