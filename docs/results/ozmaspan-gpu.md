# OzmaSpan · one local NVIDIA GPU observation

Run explicitly with a local `nvidia-smi` installation and a graph pin. Choose a new
capture path in a trusted directory. Omit `--capture` for a stdout summary only.

```sh
python -m ozagia.native_gpu --owner local --graph sensors --revision r1 \
  --edge observe --index 0 --capture gpu.json
```

The local index 0 run returned **0% GPU busy, 0% memory busy, 9.58 W power
draw and 47 °C**. The command generated no workload. The private JSON array
contained four resource observations; the file mode was `0600`. Existing files
are refused. The query requests only the four sensor fields. `gpu0` is a
capture-local alias for the selected device, independent of the supplied index.
Use graph labels that do not identify the hardware.

Each metric has its own observation ID and shares the read completion time.
The driver sampling windows are unknown (`window_ns: null`). An unavailable
field is omitted; a reported zero is retained. If no readings are available,
the CLI fails without creating a capture.

Memory busy measures the fraction of a sample period during which device memory
was read or written. **It does not establish bandwidth**: the reading provides
neither bytes transferred nor a fraction of peak throughput. These device-wide
gauges cannot attribute activity to a particular process or graph edge.
