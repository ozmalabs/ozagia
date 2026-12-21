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

## Develop and publish a Git snapshot

From a trusted local Git checkout (clone remote repositories first):

```sh
ozagia-pack import git --ref HEAD --output ../source.ozma
ozagia work ../source.ozma --output ../work
# Edit and test ../work, then select only intended changes.
ozagia-pack capture ../source.ozma --root ../work --at BASE --file src/example.py
# Repeat with --review DIGEST to commit the preview to the pack.
ozagia-pack diff ../source.ozma --from BASE
ozagia-pack publish ../source.ozma --at HEAD_GENERATION --expected GIT_BASE --message 'Update example'
# Inspect the tree and diff. Repeat with --review DIGEST to push.
```

Use the import's `head` as BASE and `commit` as GIT_BASE. `capture` accepts
repeated `--file` and `--remove` arguments. Inspect the actual edits before
approving. `publish` defaults to `--remote origin --branch main` in `--root`;
it checks the upstream base and pushes a child commit using an exact lease.
The caller's index and worktree remain unchanged. Import a fresh base for
the next publication. Git history and submodules are outside this snapshot.
Links appear as inert target text in the work directory and retain their
original Git modes on publication. Work directories contain no `.git`.

For agent work add `--goal TEXT --live --base-url URL --model MODEL` and
optionally `--api-key-env ENV_NAME` to `ozagia work`, with `OZAGIA_EVAL_LIVE=1`.
Only use trusted projects and a suitable isolated host. This invokes the native
graph agent in the projected directory; capture and publication stay explicit.

## Build and distribute programs

```sh
ozagia-pack build ../source.ozma --at BASE --trusted-build \
  --recipe scripts/ozmapack-view-linux.json --output ../view.ozma
ozagia-pack executable ../view.ozma --output ../ozagia-view
../ozagia-view --list-apertures
```

The example builds the Rust report viewer on x86-64 Linux. The host recipe
can list multiple `binaries`, each with a name, target and argv array that
writes `$OZMA_OUTPUT` from a fresh source projection. Commands run **without
a sandbox**, inheriting the caller's environment. Inspect sources and recipes
before building. The binary pack records the input generation, recipe digest,
targeted binaries and OzmaOS release index. The Linux launcher embeds the
compatible entries. Use `--ozma-list`, then `./suite NAME [arguments]` for
multiple programs. Single programs take arguments directly. Build launchers
with `cc` and OpenSSL development files. Hosts need compatible libc, libcrypto,
`/proc`, executable memfds and each program's runtime dependencies. Sign the
final executable separately for distribution; the internal checksum checks
integrity and does not establish publisher trust.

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

## Back up, transfer and recover a directory

```sh
ozagia-pack backup ../backup.ozma --root ./data
# Save the reported head separately and set HEAD to that value.
ozagia-pack send ../backup.ozma --at "$HEAD" | \
  ozagia-pack receive ../received.ozma --at "$HEAD" --max-bytes 10737418240
ozagia-pack recover ../received.ozma --at "$HEAD" --output ../restored
```

The example allows 10 GiB of incoming bytes. Choose a budget for your data.
Use an authenticated channel and an independently trusted head. Transfer
stages a full portable image with history on disk and works for source and
binary packs too. It does not transport outer sealing or physical allocations.
Keep backups on independent storage. Use a quiescent directory or snapshot.
All hidden files and mounted subtrees are included. Special files fail backup.
This profile preserves ordinary permissions, modification times, empty
directories and file contents. It omits ownership, ACLs, xattrs and sparse
layout. Linux recovery requires an absent destination outside `--root`.
By default hard links become independent files and symlinks become target
text. For trusted backups use `--hardlinks` and `--links` to restore topology;
absolute and parent-traversing symlinks are rejected when recreating links.
Use `--mode shared` on compatible aligned volumes for strict reflinks.

## Widgets as packs

```sh
ozagia-pack widget ../temperature.ozma --source temperature-widgets.json
ozagia-pack widget-inspect ../temperature.ozma
ozagia-pack readonly ../temperature.ozma --at "$HEAD" --output ../temperature.ozro
ozagia-pack ro-read ../temperature.ozro --pin "$PIN" --key widget:outdoor-temperature --limit 512
```

Start from one Widget IR object or a versioned SDK widget-set JSON file.
Use the returned `head` and `pin` from the relevant steps. The original
source is `authoring-source`. Each `widget:ID` and `relation:ID` is an
independent binding. Inspection checks packaging consistency; validate the
full schema and host capabilities separately before activation. No renderer
is started or authorized by opening a widget pack.

## Native read-only images

```sh
ozagia-pack readonly ../source.ozma --at "$HEAD" --output ../source.ozro
# Authenticate the returned header pin separately.
ozagia-pack ro-verify ../source.ozro --pin "$PIN"
ozagia-pack ro-read ../source.ozro --pin "$PIN" --key file:README.md --limit 128
```

`OZMARO01` stores native resource bindings, history, changes and relationship
indexes. `ro-read` supports historical `--at`, `--rep` and `--offset` and
returns base64 of stored bytes. It authenticates accessed pages and blocks.
`ro-verify` checks all reachable records. `--block-size` selects powers of two
from 4096 to 65536 (default 16384). Compression defaults to zlib with raw
fallback. Use `--compression none` for the minimal Rust reader, or enable
the SDK `ozmapack-boot` crate's `deflate` feature. Keep the image immutable.
Use SquashFS when the target needs a Linux mount.

Use repeated `--direct ID` with `--alignment 4096` for raw aligned resource
blocks. `--base-image OLD.ozro --pin OLD_PIN` permits verified reuse from an
ancestor while writing a complete new image. Python can also use `--compression
lz4` or `--compression zstd` with the optional lz4 or zstandard package. Use
raw or zlib for the current Rust device provider. Older readers may reject
inline values in newly generated images. External block callbacks are SDK-only.

## Read-only SquashFS and SD images

On Linux install `squashfs-tools` on the build host. Choose a codec supported
by the device kernel. Supply the trusted package head as `HEAD`.

```sh
ozagia-pack squashfs ../backup.ozma --at "$HEAD" --output ../data.squashfs \
  --compression gzip --block-size 65536 --max-bytes 67108864
ozagia-pack squashfs ../backup.ozma --at "$HEAD" --sd --output ../data.img
unsquashfs -s -offset 1048576 ../data.img
```

The default layout projects a backup as ordinary files, including hard links.
Use `--links` for safe relative symlinks. `--layout binary --target aarch64-linux`
selects programs from a matching binary release into `/bin`. `--layout pack`
embeds `/content.ozma` with history. Output is plaintext. Ownership becomes
root, timestamps become zero, and xattrs are omitted. Keep the original pack.

`--sd` adds an MBR and one Linux partition at the larger of 1 MiB and
`--alignment`. The receipt gives the byte offset, size and SHA-256. Use a
raw filesystem for existing partitions or board-specific layouts. The tool
creates files only. No bootloader, writable overlay or device flashing is
included. Verify the receipt and test on the intended board before deployment.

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
