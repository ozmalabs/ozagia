# Native workspace · eleventh integration run

[Launch instructions](native-workspace.md) · [Previous run](native-workspace-tenth.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md)

## Signed Linux runtime

The [offline runtime helper](native-runtime.md) supports versioned Ed25519 signatures and a protected local version file. Use the signed startup options on each launch to reject altered packages, lower versions and conflicting packages with the same version. **Settings → Native runtime** shows the startup result. Without the options it reports that no manifest was checked. The test used disposable keys; the operator must protect the public key, version file, wheel and runtime directory.

![Signed test runtime in Settings](../ui/preview/native-runtime.png)

## Shared reviews

**Changes → Shared review rehearsal** uses mutually authenticated TLS and the existing message authentication. Each local review controller gets temporary credentials. The fixture requires `openssl req` with `-addext`. It still uses selectable example identities and local files in one process. [Transport tests and limits](native-forge-transport.md).

## Notification delivery

The new [ozagia-notify command](native-notify.md) reads the same private subscription settings as the workspace. Run it independently with bounded polling. It emits only the event category, category label and journal sequence to standard output. The first run includes existing eligible history. A failed checkpoint after output may repeat a batch. The command installs no service and sends no desktop or network alerts.

## Verification

The combined native and project-owner selection passed 443 tests in 186.45 seconds. An overlapping 55-test selection also verified notification delivery across independent CLI processes. The offline wheel drill created and installed a signed test runtime, exercised the startup check and notification entry point, rendered all eight Qt sections and verified a saved view, a session fork and a local release.

Firefox 146.0.1 passed 180 interactions and 50 automated accessibility and reflow checks, including the encrypted shared review and the unchecked runtime status. Production release, externally reachable review, independent human acceptance and cross-machine qualification remain open under U4.
