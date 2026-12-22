"""Opt-in local runner measurements. Remote accelerator use is unknown."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from typing import Any, Mapping


def _token(value: Any) -> int | None:
    return value if type(value) is int and 0 <= value < 2**53 else None


def reported_tokens(usage: Mapping[str, Any] | None) -> dict[str, int | None]:
    usage = usage if isinstance(usage, Mapping) else {}
    return {'input_tokens': _token(usage.get('input_tokens', usage.get('prompt_tokens'))),
            'output_tokens': _token(usage.get('output_tokens', usage.get('completion_tokens')))}


def _gpu_bytes() -> int | None:
    try:
        result = subprocess.run(['/usr/bin/nvidia-smi', '--query-compute-apps=pid,used_memory',
                                 '--format=csv,noheader,nounits'], capture_output=True, text=True,
                                timeout=0.5, check=True)
        sizes = []
        for line in result.stdout.splitlines():
            fields = [part.strip() for part in line.split(',')]
            if len(fields) == 2 and fields[0] == str(os.getpid()):
                if not fields[1].isdigit():
                    return None
                sizes.append(int(fields[1]) * 1024 * 1024)
        return sum(sizes) if sizes else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def begin_call():
    started = time.monotonic_ns()
    cpu = time.thread_time_ns()

    def finish(usage, *, gpu=False):
        elapsed = time.monotonic_ns() - started
        used = time.thread_time_ns() - cpu
        peak = None
        if sys.platform.startswith('linux'):
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        return {'elapsed_ns': elapsed, 'thread_cpu_ns': used, 'process_peak_rss_bytes': peak,
                'gpu_memory_bytes': _gpu_bytes() if gpu else None, **reported_tokens(usage)}

    return finish
