# Redactions in this public repository

Eight evidence files held local filesystem paths that named a personal account or a per-user temporary folder.
Only those path prefixes were replaced: `<REPO>` (the project folder), `<SCRATCH>` (a temporary working folder) and
`<TMPDIR>` (the system's per-user temporary folder). No result, score or transcript was changed.

| Published file | SHA-256 of the private original | SHA-256 published |
|---|---|---|
| `tests/benchmark/results/v2/b6_v1_baseline_20261123/default_run_v1_console.public.txt` | kept private | `28d3f80fdbc8c2d3d8345a0bbd77cccbcab6984baad3d7e60b808aeb5df696ac` |
| `tests/benchmark/results/v2/b6_v1_baseline_20261123/default_run_v1_exit.public.txt` | kept private | `98b1f240ef0e3aeef6af5a9e59800d11d065289e71949797d2064983f96d11a5` |
| `tests/benchmark/results/v3/p5/differential.public.md` | `390351a34b2700d16dbfd7b5d4791cd6ed429e3b647ffc8a1d7813c43e67f091` | `918c3cf334b28bad8680544892a2367ff0b588af6313c55ad3ee742cd5c0b91e` |
| `tests/benchmark/results/v3/p5/differential_arm_A.public.json` | `a18835bd26d65ab4d5304f22cfd527e62703471d7d04f7db802cdfcb86d4958a` | `0fe4513313dbf2335b72f11aa27d0ca2316d92a94d5ea49a51b161898ca518c6` |
| `tests/benchmark/results/v3/p5/differential_arm_B.public.json` | `0b86f63d675adb72378f8d815d86de6a94e2b8525f48ca1ee1b5bdc218b541be` | `21dbcba010458b7206108f10d1d1e857054d8ccf52bc638e450dc7edd0b7f1ee` |
| `tests/benchmark/results/v3/p5/differential_arm_C.public.json` | `dcdb8eafa8f5734c10f2e84681029359eec6d1dd684b0b8b1b3e0100eedec638` | `1169d0aa732ecde74622783fd1034e183282e17dcd3313087cdb4ac09bcbd81d` |
| `tests/benchmark/results/v3/p5/differential_summary.public.json` | `83d5c07b4ed26450c4468f5b0869a20ed36be87c25d2de72b9b03883a625258f` | `78f6031ca3b84d1ba76ea3fd929ea6f05e20bc256e9e80fcee7db0220f8630a1` |
| `tests/benchmark/results/v3/p5/parser_experiment.public.json` | `b4a574cd9ea34a6ba8afcdfbcab6b970b0c62c2ae0e7694ffc7c6fba2af79c0d` | `866bfcef3f527c5252e493147c880a481348f13a0e6ffc404a67eb3f1045e804` |

Changed: the `--log` argument and the `transcripts:` line in the two default-run files, `params_file` and
`seller_file` in the JSON files, and the arm table in `differential.public.md`.

## Verifying

- `docs/V1_PUBLIC_MANIFEST.sha256` (run from the repository root): 50 of 51. The missing file, `submission/abstract.md`, is an early abstract draft withheld from this release.
- `PUBLIC_MANIFEST.sha256` (run inside the baseline evidence folder): 8 of 8.
- `docs/V1_MANIFEST.sha256` is unchanged and matches 44 of 51; it reports the six redacted originals and the withheld draft as missing. The original baseline manifest is kept privately.

## Private provenance record

Commitment: `09caa86ff7f313aaada1a72b888a00ade9b2dd500ce97c57a644610504cc86f8`

It is the SHA-256 of a random 256-bit salt line followed by an index of the original manifests and the
eight originals, all kept privately. A reviewer who is given the salt, index and files can recompute it
and compare each published file with its original.

## Limits

- The originals are kept privately. Nothing in this repository lets a reader check them.
- The private commit `f5391cf` named in some records is not part of this history.
- The default-run log (`e0de4aa1...0692`) is unredacted and can be reproduced with the official evaluator.
