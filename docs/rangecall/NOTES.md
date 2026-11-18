# RangeCall — requests outside `src/rangecall`, `test/rangecall` and `docs/rangecall`

1. **README.** SPEC §1.4 asks that the known limits of RangeCall be stated wherever RangeCall is described.
   If the repository README describes RangeCall, please add the eleven known limits as listed in
   `docs/rangecall/RESULT.md` ("Known limits"), or a link to that section.
2. **Size check command.** `FOUNDRY_PROFILE=rangecall forge build --sizes` exits non-zero because the
   test-only `RangeCallHookHarness` is above EIP-170 (it is deployed with `deployCodeTo`, which does not
   enforce the limit). Any CI step that checks sizes should run
   `FOUNDRY_PROFILE=rangecall forge build --sizes --skip "test/**"`, which reports the production
   `RangeCallHook` at 24,423 B and exits zero. No change to `foundry.toml` is needed.
