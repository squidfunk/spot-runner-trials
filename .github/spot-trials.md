# Spot runner trials

The manual [Spot trials workflow](workflows/spot-trials.yml) measures cold Rust
builds and validates cross-built output on native target hardware. It uses
Nushell source `2141b6b6e14a43954914d61f981a02c183b1e10a` and Rust 1.99.1.

Program compilation is an offline, locked release build of the main `nu`
package with its default features, fresh Cargo/target directories and no compiler
cache. It does not build every workspace program or optional feature. Spot uses
four Cargo jobs; the hosted planning baseline uses two.

Cross builds also compile the selected `nu-utils` library tests with debug
assertions enabled. The native target job verifies executable hashes and ELF/PE
architecture, runs the program version check and executes those precompiled
tests. This initial 32-test proof is not a full Nushell integration-test,
doctest, packaging or release qualification.

## Initial cold-build evidence

| Output target | Cross-build host | Program compilation | Native validation |
| --- | --- | ---: | --- |
| Windows x64 | Linux x64, four-core C8a | 279.660 s | Program smoke and 32/32 tests passed |
| Linux ARM64 | Linux x64, four-core C8a | 263.113 s | Program smoke and 32/32 tests passed |
| Windows ARM64 | Linux x64, four-core C8a | 263.976 s | Program smoke and 32/32 tests passed |

The native Linux ARM program compilation sample on four-core C8g was 308.079 s.
These are single samples. The native GitHub Windows x64 baseline passed the
same 32 tests: program compilation took 866.704 s and the complete job 957 s.
The Windows ARM64 native baseline also passed the same 32 tests: compilation
took 1297.265 s and the complete job 1512 s. SDK setup,
dependency fetching, test compilation, artifact transfer and native execution
are separate from the program compilation column.

The Windows ARM64 executable also passed an independent check for its ARM64 PE
header, icon/group-icon and version resources. The resource-helper prefix warning
does not select the final CPU target; its MSVC route uses llvm-rc.

Temporary workers use one-job registrations and bounded lifetimes. Successful
native validation is followed by artifact deletion; worker, root-volume and
registration cleanup are independently observed. Failed attempts and their
costs remain part of the experiment evidence.

## Qualification plan

The acceptance gate is matching intended features and relevant tests passing on
native target hardware, followed by measured build time and pipeline cost.
Byte-for-byte equality between independently compiled binaries is not required.
Exact hashes remain required when transferring the executable that will be
tested, packaged or signed.

1. **Match inputs and runtime requirements.** Record the source and lockfile,
   Rust version, output triple, enabled features, release profile and portable
   CPU baseline. Record C/C++ compiler/linker and SDK/CRT or glibc requirements.
   Inspect build scripts for host-versus-target assumptions; keep the intended
   output's architecture, ABI, features and supported runtime floor consistent.
2. **Build the native baseline.** Start with Windows x64, then Windows ARM64.
   Build the same program and test scope on native GitHub runners with fresh
   compilation caches and two Cargo jobs for the private-runner estimate.
   Retain the four-core cross-build route. Record setup, fetch, program build,
   test build, target execution and full-workflow timings separately. Preserve
   the existing native Linux ARM measurement; repeat only for missing test
   coverage or changed inputs.
3. **Run matched functional checks.** Execute both native and cross-built
   programs on the same target host image. Retain the 32 selected library tests
   and add a small shared program-level fixture set: pipelines/structured data,
   Unicode and paths, files, process arguments/exit codes, SQLite and TLS.
   Prefer existing upstream cases and fixture data. Compare expected output,
   exit status, stderr and side effects. Record expected, passed, ignored and
   filtered counts; investigate unexpected differences rather than skipping
   failing checks.
4. **Decide per target.** Require the intended features/runtime contract and
   the matched test set to pass. Compare measured total time and cost, including
   SDK setup, startup/cleanup, artifact transfer and short native jobs. Keep
   hypothetical native-build timings out of benchmark results. Investigate
   reproducible runtime regressions before adopting a route. Preserve hashes,
   manifests and test receipts, then remove temporary output and compute.

## Input and runtime review

Both Windows routes use the same pinned source and lockfile, Rust release,
package/default features and release profile (`opt-level=3`, thin LTO, stripped
debug information). Their separate library test builds enable debug assertions.
No target CPU override is introduced by the harness. The native x64 version
record confirms the expected default feature names, including SQLite and
rustls TLS. Both paired Windows proofs captured the cross-built feature record
on target hardware and matched it to the corresponding native program.

The source's `.cargo/config.toml` statically links the CRT for Windows x64 and
sets its stack size. It has no equivalent Windows ARM64 override. Both routes
inherit these same source settings, but dependency imports, runtime library
availability and supported Windows versions still need explicit comparison.
Successful execution on one current hosted Windows image proves only that image.
The root build script chooses Windows resources using Cargo's output target OS
and architecture. The different MSVC/Clang SDK implementations remain part of
the qualification contract rather than an assumption of identical output.

## Test transfer limits

The [Nu integration harness](../crates/nu-test-support/src/harness/mod.rs) needs a
portability check before expanding compiler-free execution. Its
`NU_TEST_SKIP_DEPS_BUILD` option skips helper compilation, but the harness still
calls `cargo metadata` for the target directory. Fixture paths also derive from
`CARGO_MANIFEST_DIR`. Precompile required helpers, carry fixture data and prove
relocation or review a small adapter before claiming broader suite coverage.
Doctests and tests that deliberately compile code need separate accounting.

[Cargo build scripts](https://doc.rust-lang.org/cargo/reference/build-scripts.html)
and [nextest build/run archives](https://nexte.st/docs/ci-features/archiving/)
provide reference mechanisms. A nextest migration is optional for the initial
small fixture comparison. Packaging/signing and other operating systems require
their own native validation before release adoption.

## Paired Windows fixture trial

The optional `qualify=true` Spot input retains the existing cross-built unit-test
check, then rebuilds the same source natively on that Windows host and runs both
programs against nine shared fixtures. Both unit-test executables must still pass
all 32 selected tests. A cross-program-only fixture preflight runs before the
long native compilation; it is labeled separately and is not a paired proof.

The fixtures check pipelines, JSON, CSV, Unicode file contents, subprocess
arguments/stdout/stderr/exit codes, SQLite contents, and TLS rejection of an
untrusted certificate, acceptance after explicit trust and hostname rejection.
TLS uses a loopback server and a public test certificate/key, with temporary
LocalMachine trust removed afterward. No external test website is involved.
The scripts also compare actual target/source/default features and record direct
and delay-load DLL imports. Import lists may differ between compiler toolchains;
oldest-supported Windows compatibility still requires separate target testing.

The native qualification rebuild uses all four hosted CPUs to reduce trial time.
Its timing is separate from the existing two-job private-runner baseline. The
Windows job is bounded to 40 minutes. AWS worker lifetime limits are unchanged;
the operator uses `--qualify` only to extend observation after VM cleanup. No new
AWS resource is introduced. Both paired Windows runs passed; see the retained results below.

A failed fixture can be checked again with `runner=artifact-windows`,
`artifact_run=<original Spot run>` and the matching Windows target. Admission
requires this fork, owner, branch, manual workflow, first attempt and a successful
Spot job with the exact host/output labels. Downloaded manifests/hashes and PE
headers are checked again. This path creates no AWS worker and is used for
harness diagnosis before another compilation. Successful retained artifacts are
removed after their eventual proof.

## Paired proof checkpoint

[Retained results](spot-trials-results.json) record the completed native Windows
baselines and x64 paired proof. Both x64 programs passed the same 32 named unit
tests and nine program fixtures; actual default features and direct/delay DLL
imports matched. The successful proof is run `46263837332`, with helper
`0653e7b`. Its retained cross artifact was deleted after verification.

The additional four-job native confirmation ran on Intel Xeon 8573C and took
1041.437 s for program compilation; the earlier two-job timing baseline ran on
AMD EPYC 9V45 and took 866.704 s. These remain separate samples, not a comparison
of job-count performance on identical hardware. The ARM64 paired proof also passed in `46265548660`, with 32 matching named
unit tests, nine fixtures, matching features/imports and verified CA cleanup.

Fixture failures were diagnosed by replaying the same hash-checked artifact on
public Windows runners, without new AWS workers. Fixes corrected strict X.509
identifiers, Python SQLite handle closure, Windows TLS error classification,
certificate-provider/noninteractive trust setup and console JSON encoding.
No application source or expected functional outcomes were changed.

Both Windows paired proofs are complete. ARM64 native confirmation used four
Cobalt 100 cores and took 647.704 s for program compilation, versus 1297.265 s
with two Cargo jobs in its earlier timing baseline. Confirmation rebuilds remain
separate from the proposed compiler-free target validation route and its cost.
All current trial artifacts and runner registrations are gone; the manual
workflow and the original AWS autoscaler are disabled. Retained prototype
infrastructure/storage remains unchanged. The collector now waits for a delayed
post-delete artifact listing rather than treating its first stale response as
a failed proof. No functional test was skipped or weakened for cleanup.

This demonstrates the chosen Nu behavior on current native Windows x64/ARM64
hosts. It is a basis for a Studio experiment, not full release qualification.
Minimum client OS/runtime support, SDK licensing and Studio-specific tests,
packaging/signing still need their own review. Warm-cache performance was not
measured. These initial samples used a third-party ARM SDK bundle. The Microsoft
SDK replacement below passed separately; original timing samples remain intact.

## Microsoft SDK and CI runtime checkpoint

The current helper replaces the community ARM sysroot bundle with SDK/CRT files
from Microsoft. `windows-sdk.json` pins the actual package-manifest bytes,
VS 2022 CRT component 14.44.17.14 (package 14.44.35220), and SDK 10.0.26100
(package 10.0.26100.18). The Microsoft channel advertises an incorrect manifest
checksum, a behavior documented by upstream xwin; the independent actual-content
SHA-256 in this lock is mandatory. Every SDK/CRT payload is checked by xwin
against that locked manifest. No third-party SDK bundle fallback is used.

The adapter seeds only the exact cache format inspected in pinned cargo-xwin
0.24.2/xwin 0.10.0. Cache-key consistency, host/redirect restrictions and manifest
content are checked before SDK setup. Its direct cache command stops on failure
instead of retrying via a new mutable manifest. Cold trials reject pre-existing
DONE markers. ARM GNU-Clang headers and libraries are assembled with symlinks;
headers follow cargo-xwin's CRT/UCRT/UM/shared/WinRT search order, with differing
shadowed headers and their hashes recorded. Library conflicts cause failure,
and vendor file contents remain unchanged. The first ARM setup correctly stopped
at the CRT/SDK `sal.h` collision; the adapter now models ordered header lookup
instead of treating that legitimate duplicate as a corrupt SDK.
The existing case/Clang-intrinsic overlay and early C probe remain in use.

Default Windows validation now runs the 32 unit tests and nine program fixtures
without native compilation, and compares imports to the retained native proof.
The x64 host is Windows Server 2022, matching Studio current CI; ARM remains
Windows 11 ARM. This validates an existing CI floor, not every Windows 10 client
build. Studio files were read only. Warm caches and SDK licensing conclusions
remain outside this trial. Both fresh builds passed: x64 in run `46269661467`
and ARM64 in `46271107758`. Each ran all 32 selected unit tests and nine program
fixtures; imports matched its retained native reference and temporary CA trust
was removed. No native program compilation was repeated.

| Output | SDK/tool setup | Program compilation | Pipeline elapsed | Private pipeline estimate |
| --- | ---: | ---: | ---: | ---: |
| Windows x64 | 173.301 s | 265.255 s | 553.689 s | $0.0244 |
| Windows ARM64 | 166.684 s | 250.362 s | 549.701 s | $0.0240 |

Pipeline elapsed runs from the operator request through observed native checks;
worker cleanup is also complete. Estimates include compute, 40 GiB gp3, public
IPv4 and one rounded Windows validation minute at private rates. The native
Windows checks took 24 s and 41 s respectively; these standard hosted jobs were
free on this public fork. Shared services, transfer and taxes are excluded.
Against the earlier native private-rate baselines, these samples save about 85%
for x64 and 91% for ARM64. This is measured Nu scope, not a Studio forecast.

The failed ARM SDK setup (`46270492983`) cost an estimated $0.0065 in worker
usage and remains in the results. All three Microsoft SDK attempts used about
$0.0349 of worker compute/storage/IPv4. No workers, trial disks/interfaces,
registrations, active runs or retained artifacts remain. The workflow and
original autoscaler are disabled. Retained infrastructure/storage is unchanged.
