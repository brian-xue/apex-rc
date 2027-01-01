# RC3 public distribution checklist

Keep this candidate local. The repository changes are reviewable separately from redistribution of a finished application. The inventory is evidence for the owner’s review, not a license grant. Review changes to any input before reusing this checklist.

## Source and data

- The game tree lacks a top-level license. Confirm the owner's rights, contributor terms, application terms, icon and wordmark. Do not apply the research license to the game.
- Keep [the research MIT notice](https://github.com/brian-xue/residual-rl-mpc-racing/blob/ee672bb7956bc8085537745d358c10c02dc8ead1/LICENSE) and the separate [Gym-Khana 1.2.0 notice](https://github.com/brian-xue/residual-rl-mpc-racing/blob/ee672bb7956bc8085537745d358c10c02dc8ead1/pilot/GYMKHANA-LICENSE) with the shared ST functions and compiled versions. Preserve the exact exporter commit in history. The source changes do not add copies of the external track archives.
- The [v1.4.0 archives](https://github.com/TeoIlie/F1TENTH_Racetracks/releases/tag/v1.4.0) come from [ed9384d](https://github.com/TeoIlie/F1TENTH_Racetracks/tree/ed9384da1c533ddab2aaea0453540fab28f0017c). They contain 22 PNGs, 22 centerlines, 20 racelines and 22 map configurations used by this player. All but six image name references in configuration files match the [GPLv3 upstream tree](https://github.com/f1tenth/f1tenth_racetracks/tree/b95c4eff766f6367d66b310ea20cd2c9563712c0) byte for byte, allowing for renamed paths. The fork's missing root license does not remove upstream obligations.
- Account for [TUM's database](https://github.com/TUMFTM/racetrack-database), [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) and imagery provenance. Confirm the applicable permissions, attribution, database rights and compatibility of terms. Include occupancy masks, reference lines, the Montreal and Shanghai replacements, starts and gates in the review. Prepare preferred source files, conversion scripts, license texts, notices and a dated change list for a separately identifiable data pack if cleared. Get a specific determination about the game and data boundary.
- Match all three trained exports with [the policy manifest](https://github.com/brian-xue/residual-rl-mpc-racing/blob/ee672bb7956bc8085537745d358c10c02dc8ead1/policies/manifest.json) and [v1.0.0](https://github.com/brian-xue/residual-rl-mpc-racing/releases/tag/v1.0.0). Confirm distribution rights for the weights and any relevant training data with their owners.

## Prepare the companion notices

The stripped interpreter omits the full build's library license directory. OSQP 1.1.3 builds [core v1.0.0](https://github.com/osqp/osqp-python/blob/v1.1.3/CMakeLists.txt) with a separately credited AMD implementation. The uvloop 0.24.0 source package carries the two libuv 1.53.0 runtime license files separately from uvloop’s own license. In an empty staging area, download the matching review inputs and run the helper from the game checkout. The command validates all three SHA-256 digests, extracts only notice material and creates a new directory. No network access is needed during play.

```sh
stage="$(mktemp -d)"
curl -fLSs 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.11.18%2B20261026-aarch64-apple-darwin-pgo%2Blto-full.tar.zst' -o "$stage/python.tar.zst"
curl -fLSs 'https://raw.githubusercontent.com/osqp/osqp/v1.0.0/algebra/_common/lin_sys/qdldl/amd/LICENSE' -o "$stage/AMD"
curl -fLSs 'https://files.pythonhosted.org/packages/4f/07/10cae3b876535a0b9d7fedbafb15a25b3c076aad6908cf06810c9447c453/uvloop-0.24.0.tar.gz' -o "$stage/uvloop.tar.gz"
python3 -IB local_player/supplement.py "$stage/python.tar.zst" "$stage/AMD" "$stage/uvloop.tar.gz" "$stage/notices"
```

- Carry the verified texts with each approved distribution, alongside the existing interpreter, Python package, frontend and OFL notices. Retain the [CPython license](https://docs.python.org/3.11/license.html) and describe the relocated sysconfig settings and standard library selection. Check all native dependencies in the final files. [Cython's terms for generated output](https://github.com/cython/cython/blob/3.3.2/COPYING.txt) leave input licenses in place.
- Resolve [GEOS](https://libgeos.org/), libquadmath, the GCC runtime exception and nested autocommand before release. Include the applicable GPL and LGPL texts, prominent notices, corresponding sources, build instructions and a practical replacement or relinking path where required. Verify that package integrity checks, signing and end-user terms allow that path, including debugging permitted modifications. Review library-specific terms and the codec notices in the Pillow wheel. A scanner cannot establish compliance.
- Complete the source and binary review before distribution. Sign nested code and the bundle, verify, notarize and staple. Recompute the inventory and digests for the new bytes. Repeat acceptance, Finder launch, offline use and upgrade on clean machines with a browser-downloaded copy. Keep all earlier trials and failures.
