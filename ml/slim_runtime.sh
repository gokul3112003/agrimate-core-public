#!/bin/sh
# Take out of the Debian Python image what the card reader never runs. Called by the Dockerfile
# after every install step (there is no apt, pip or perl left afterwards). Same file as in edge-sentinel.
#
# Why: on 23 Dec 2026 the base image carried 2 critical and 61 high findings that Debian does not
# fix. Perl, the login and mount tools, the package manager and pip are only useful to someone who
# has already broken in. A shell and coreutils stay, for support.
set -eu
trusted_roots() { python -c 'import ssl; print(ssl.create_default_context().cert_store_stats()["x509_ca"])'; }
roots="$(trusted_roots)"

# pip, and the copy of pip that ensurepip would reinstall.
python -m pip uninstall -q -y pip
rm -rf "$(python -c 'import ensurepip, os; print(os.path.dirname(ensurepip.__file__))')"

# Purged together, so that no package is left half configured. The order inside does not matter.
# "essential" means essential for a Debian system that installs packages; this image never does.
# The openssl package stays: it owns the links through which Python finds the trusted root certificates.
export DEBIAN_FRONTEND=noninteractive
dpkg --purge --force-remove-essential --force-remove-protected --force-depends \
  adduser apt bsdutils debconf init-system-helpers libapt-pkg7.0 libblkid1 liblastlog2-2 libmount1 \
  libsmartcols1 login login.defs mount ncurses-base ncurses-bin passwd perl-base sqv \
  sysvinit-utils util-linux > /tmp/purge.log 2>&1 || { cat /tmp/purge.log; exit 1; }
rm -rf /tmp/purge.log /var/cache/* /var/log/* /var/lib/apt

# What must be gone is gone; TLS trusts the same roots; every standard-library extension module loads.
for tool in perl apt-get mount su login passwd; do
  if command -v "$tool" > /dev/null; then echo "still present: $tool"; exit 1; fi
done
[ "$roots" -gt 0 ] && [ "$(trusted_roots)" = "$roots" ] || { echo "trusted root certificates were lost"; exit 1; }
python - <<'PY'
import importlib.util, pathlib, sysconfig
if importlib.util.find_spec("pip"):
    raise SystemExit("pip is still importable")
ext = pathlib.Path(sysconfig.get_config_var("DESTSHARED"))
names = sorted({p.name.split(".")[0] for p in ext.glob("*.so")} - {"_tkinter"})
for name in names:
    importlib.import_module(name)
print(f"runtime slimmed; {len(names)} extension modules load")
PY
