# zforge: keep Klipper's memory in RAM, out of swap.
#
# Installed by zforge as the stock Python's sitecustomize.py, which Python
# runs at startup. In any process but Klipper (klippy.py) it does nothing.
#
# Why: with 110 MB of RAM, the kernel moves Klipper's idle memory to the swap
# file on the eMMC. When Klipper needs it again (e.g. at the start of the
# touchscreen's vibration test), reading it back stalls Klipper for tens of
# milliseconds, and the mainboard shuts down with "Timer too close".
#
# What: mlockall(MCL_CURRENT | MCL_FUTURE | MCL_ONFAULT) in Klipper, so pages
# it has used stay in RAM. MCL_ONFAULT locks pages only once they're used: the
# reserved-but-unused parts of Klipper's address space (thread stacks, arenas)
# aren't pulled into RAM. Forked children (the vibration test's frequency
# calculation, the accelerometer data writer) don't inherit locks, so an
# at-fork hook locks them too, unless memory is already short.
#
# Off: KLIPPER_MLOCK=off in /data/.zforge/etc/zforge.conf (then restart
# Klipper), `zforge disable`, or zforge not installed.
#
# Copyright (C) 2026 zforge contributors. GPLv3.


def _zforge_mlock():
    import os

    zf = "/data/.zforge"
    try:
        with open("/proc/self/cmdline", "rb") as f:
            argv = f.read().split(b"\0")
    except OSError:
        return
    if not any(a.endswith(b"/klippy/klippy.py") for a in argv[1:3]):
        return
    if not os.path.exists(zf + "/bin/zforge") or os.path.exists(zf + "/disabled"):
        return
    try:
        with open(zf + "/etc/zforge.conf") as f:
            for line in f:
                if line.strip().replace('"', "") == "KLIPPER_MLOCK=off":
                    return
    except OSError:
        pass

    def log(msg):
        try:
            with open(zf + "/var/log/klipper-mlock.log", "a") as f:
                f.write("%d %s\n" % (os.getpid(), msg))
        except OSError:
            pass

    try:
        import cffi
        ffi = cffi.FFI()
        ffi.cdef("int mlockall(int flags);")
        libc = ffi.dlopen(None)
    except Exception as e:
        log("klippy: can't lock memory (cffi: %r)" % (e,))
        return
    MCL_CURRENT, MCL_FUTURE, MCL_ONFAULT = 1, 2, 4
    flags = MCL_CURRENT | MCL_FUTURE | MCL_ONFAULT

    def lock(who):
        if libc.mlockall(flags) != 0:
            log("%s: mlockall failed, errno %d" % (who, ffi.errno))
        else:
            log("%s: memory locked" % who)

    # A forked child locks only if this much memory is available, so a large
    # calculation can't lock the printer out of RAM.
    child_min_kb = 24 * 1024

    def lock_child():
        try:
            with open("/proc/meminfo") as f:
                avail = next(int(l.split()[1]) for l in f if l.startswith("MemAvailable:"))
        except Exception:
            avail = 0
        if avail < child_min_kb:
            log("child: not locked, only %d kB available" % avail)
            return
        lock("child")

    lock("klippy")
    os.register_at_fork(after_in_child=lock_child)


try:
    _zforge_mlock()
except Exception:
    pass  # never get in the way of Python starting
del _zforge_mlock
