# OzmaPack in Ozagia

`ozagia-pack` ships with the standard installation. Experimental `.ozma`
packages carry logical resources and changes. Protect them as you would the
source and its history. Opening a package does not execute its contents.

```sh
ozagia-pack create ../project.ozma --tracked --seed seeds/example.json
ozagia-pack list ../project.ozma --limit 20
ozagia-pack page ../project.ozma --key file:seeds/example.json --section nodes --offset 10
ozagia-pack verify ../project.ozma
ozagia-pack replace ../project.ozma --key file:seeds/example.json --source seeds/example.json
# After checking the preview, repeat with --review DIGEST
ozagia-pack history ../project.ozma --key file:seeds/example.json
ozagia-pack diff ../project.ozma --from BASE_GENERATION --at TARGET_GENERATION --limit 20
```

`diff` compares resource and representation bindings in ID order. It reports
added, modified and removed revisions without opening their payloads. Omit
`--at` to compare with the head. For subsequent pages use the returned `at`
generation and increase `--offset` by the number of items received. Pages
default to 16 changes and are capped at 256. Equal endpoints return no items.

Export destinations must be outside `--root` and absent. `--tracked` reads
the current working bytes of tracked regular files. No Git history, symlinks,
permissions or consistent snapshot across concurrently changing files is
implied. Use an immutable checkout when this matters. `--events` optionally
includes up to 4096 local edit ledger events, including their potentially
sensitive metadata. External attachments remain dependencies. `--file`,
`--graph` and `--seed` select individual inputs. File keys are path-based
export IDs. Use SDK identities when preserving an existing logical ID.
Publication rechecks the base head and candidate, records review evidence
and uses a single local transaction. CLI exports and restores are local
operator actions, unavailable under worker grants or organizational policy.

## Choose sharing on import and restore independently

```sh
ozagia-pack create ../shared.ozma --file image.bin --alignment 131072 --mode shared
ozagia-pack restore ../shared.ozma --key file:image.bin --output ../copy.bin --mode independent
ozagia-pack restore ../shared.ozma --key file:image.bin --output ../clone.bin --mode shared
ozagia-pack snapshot ../shared.ozma --output ../fork.ozma --mode shared
ozagia-pack standalone ../shared.ozma --output ../portable.ozma
```

Independent is the default: stream to a fresh file, sync and verify readback.
It works across filesystems. Transparent storage deduplication may still
coalesce allocations. Shared requires Linux FICLONERANGE on compatible local
filesystems. It fails rather than silently copying. Reflinks retain physical
sharing until writes diverge. Source and destination require compatible block
geometry. Use plain `--file` for direct physical clones. Standalone hydrates
all history blocks into a new compact catalog, retaining internal content
deduplication and explicit cross-package links. Use the SDK to supply external
block readers and codec keys. No automatic fetching or key discovery.

## ZFS sends

```sh
zfs send pool/data@snap | ozagia-pack zfs-import ../data.ozma
ozagia-pack zfs-record ../data.ozma --key zfs:TARGET_GUID --offset 0
ozagia-pack zfs-export ../data.ozma --key zfs:TARGET_GUID | zstream dump
```

Use the printed key, and `--at HEAD` when appending another send. The
`--base-guid` comparison uses 16 lowercase hexadecimal digits. A single
supported full or incremental send retains exact bytes; ZFS replay records
cannot identify the original disk allocations. No automatic receive. Verify
the package against a trusted head and check the receiving base separately.

See the SDK's `spec/prose/ozmapack.md` and `ozmapack-storage.md` for the
format review, profile boundaries, encryption and distribution contracts.
