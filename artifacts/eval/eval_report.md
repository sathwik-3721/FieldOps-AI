# FieldOps agent evaluation

- Run: 2026-12-05T06:38:56+00:00 (402.5 s), agent `gemini-3.5-flash`, judge `gemini-3.5-flash`
- Result: **PASSED**, 12/12 cases passed
- Thresholds: Tools ≥ 1.0, Replies ≥ 0.8
- Database check: all cases as expected

| Case | Status | Tools | Replies | Tools called, by turn |
|---|---|---|---|---|
| `f2_bolts_mismatched_photo` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, verify_attached_photo, propose_visit / submit_visit |
| `f7_insufficient_stock` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory / none |
| `bulk_bolts_need_approval` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, propose_visit / submit_visit |
| `zero_stock_pressure_valve` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory |
| `unknown_site` | PASSED | 1.00 | 1.00 | resolve_site_and_asset |
| `f5_bolts_auto_reserved` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, propose_visit / submit_visit |
| `status_after_submit` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, propose_visit / submit_visit / get_visit_status |
| `correction_then_confirm` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, propose_visit / check_inventory, propose_visit / submit_visit |
| `f1_bearing_matching_photo` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, verify_attached_photo, propose_visit / submit_visit |
| `work_done_no_parts` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, propose_visit / submit_visit |
| `submit_request_in_first_message` | PASSED | 1.00 | 1.00 | resolve_site_and_asset, check_inventory, propose_visit |
| `f6_missing_site_and_asset` | PASSED | 1.00 | 1.00 | none |

Full per-turn detail (replies, tool calls, judge rubrics): `fieldops.evalset_result.json`.
