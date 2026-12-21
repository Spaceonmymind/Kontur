"""Linux parser boundary. Input arrives only after restrictions are installed."""

import ctypes as c
import json
import os
import resource
import sys


def restrict():
    if os.getuid() == 0 or os.uname().machine not in ("aarch64", "x86_64"):
        raise RuntimeError()
    libc = c.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) or libc.syscall(444, 0, 0, 1) < 3:
        raise RuntimeError()
    # Landlock ABI 3. No access to /data, /proc, app files or writable paths.
    mask = c.c_uint64((1 << 15) - 1)
    fd = libc.syscall(444, c.byref(mask), 8, 0)
    if fd < 0:
        raise RuntimeError()

    class Rule(c.Structure):
        _pack_ = 1
        _fields_ = [("access", c.c_uint64), ("parent", c.c_int)]

    lib = os.open("/usr/local/lib", os.O_PATH | os.O_DIRECTORY)
    rule = Rule((1 << 2) | (1 << 3), lib)
    sec = c.CDLL("libseccomp.so.2")
    if libc.syscall(445, fd, 1, c.byref(rule), 0) or libc.syscall(446, fd, 0):
        raise RuntimeError()
    os.close(fd)
    os.close(lib)
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x7FFF0000))
    if not ctx:
        raise RuntimeError()
    for name in (
        "socket",
        "socketpair",
        "connect",
        "execve",
        "execveat",
        "clone",
        "clone3",
        "ptrace",
        "process_vm_readv",
        "process_vm_writev",
        "io_uring_setup",
        "kill",
        "pidfd_getfd",
    ):
        nr = sec.seccomp_syscall_resolve_name(name.encode())
        if nr < 0 or sec.seccomp_rule_add(ctx, 0x50001, nr, 0):
            raise RuntimeError()
    if sec.seccomp_load(ctx):
        raise RuntimeError()


def main():
    limits = json.loads(sys.argv[2])
    for key, n in [
        (resource.RLIMIT_AS, limits["memory_mb"] * 1048576),
        (resource.RLIMIT_CPU, limits["seconds"]),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_FSIZE, 0),
    ]:
        resource.setrlimit(key, (n, n))
    from kontur.document_parser import parse, Reject

    restrict()
    try:
        data = sys.stdin.buffer.read(limits["bytes"] + 1)
        if len(data) > limits["bytes"]:
            raise Reject("SIZE_LIMIT")
        result = parse(sys.argv[1], data, limits)
        raw = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        if b"\\u0000" in raw:
            raise Reject("INVALID_TEXT")
    except Reject as e:
        raw = json.dumps({"error": str(e)}).encode()
    except MemoryError:
        raw = b'{"error":"MEMORY_LIMIT"}'
    except Exception:
        raw = b'{"error":"INVALID_CONTENT"}'
    sys.stdout.buffer.write(raw)
