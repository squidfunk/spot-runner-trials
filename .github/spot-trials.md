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

## Current evidence

| Output target | Cross-build host | Program compilation | Native validation |
| --- | --- | ---: | --- |
| Windows x64 | Linux x64, four-core C8a | 279.660 s | Program smoke and 32/32 tests passed |
| Linux ARM64 | Linux x64, four-core C8a | 263.113 s | Program smoke and 32/32 tests passed |
| Windows ARM64 | Linux x64, four-core C8a | 263.976 s | Program smoke and 32/32 tests passed |

The native Linux ARM program compilation sample on four-core C8g was 308.079 s.
These are single samples. A native GitHub Windows compilation baseline has not
been measured. SDK setup, dependency fetching, test compilation, artifact transfer
and native execution are separate from the program compilation column.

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
