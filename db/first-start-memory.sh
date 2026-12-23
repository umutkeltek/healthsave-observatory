# Sourced by the database image on its first start, before 001_timescaledb_tune.sh.
# That script reads /sys/fs/cgroup/memory.max. Where the kernel's memory controller
# is off (the default on Raspberry Pi OS) the file is missing, the script passes
# 0 bytes on and stops, and the install ends with "container ... is unhealthy".
# Then hand it the machine's own memory. Keep this file non-executable: it has to
# be sourced for the value to reach the next script.
if [ -z "${TS_TUNE_MEMORY:-}" ] \
    && [ -f /sys/fs/cgroup/cgroup.controllers ] \
    && [ ! -f /sys/fs/cgroup/memory.max ]; then
    TS_TUNE_MEMORY="$(awk '/^MemTotal:/ { print int($2 / 1024) }' /proc/meminfo)MB"
    export TS_TUNE_MEMORY
fi
