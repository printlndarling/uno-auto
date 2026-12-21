# Phase 6 offline replay regression — runs 234748 / 235122 / 235350

- timestamp: 2026-12-20 00:54:15
- all checks pass: **True**
- saved frames replayed: 52 per mode
- official 100-run warm benchmark compute p95: 76.3 ms
- official VRAM: {'device': 'NVIDIA GeForce RTX 5060 Laptop GPU', 'torch_version': '2.14.1+cu130', 'cuda_version': '13.0', 'allocated_mb': 48.86, 'max_allocated_mb': 63.57, 'reserved_mb': 98.0, 'max_reserved_mb': 98.0}
- Gold-43 semantic diff: {'compared': 43, 'diffs': 0}; r02 semantic diff: {'compared': 107, 'diffs': 0}
- frozen Gold-43 SHA256: 90109a839506c956f6da5ba32781ca9ef246a0d7196fe1708819b753cc8ee2e3 (unchanged=True)
- replay saved-frame compute ms sequential: p50=84.52 p95=117.14 max=1348.55 (annotated rec frames; informational)
- replay saved-frame compute ms per-frame reset: p50=85.27 p95=101.76 max=147.67 (informational)

## Checks
- PASS `no_opening_fake_lack_all_3_runs`
- PASS `f62_no_fake_lack_seq`
- PASS `f62_no_fake_lack_per_frame`
- PASS `f62_no_fake_lack_reason`
- PASS `f538_fixed_draw_play_yellow6`
- PASS `f565_fixed_draw_play_red4`
- PASS `f288_rationale_fixed_no_hardcode`
- PASS `direction_no_erratic_flips_frames_91_110_187`
- PASS `official_benchmark_compute_p95_under_100ms`
- PASS `official_benchmark_vram_under_200mb`
- PASS `gold43_zero_semantic_regression`
- PASS `r02_zero_semantic_regression`
- PASS `frozen_gold43_annotations_sha_unchanged`

## Key frames
### 234748 (26 saved frames)
- f62: hist `P` / new `P` drawn=`None` reason=`中期保留功能牌, 优先出普通数字牌绿8, 同时照顾队友绿色` lacks=`{}` opening=`True`
- f91: hist `P` / new `N` drawn=`None` reason=`` lacks=`{}` opening=`True`
- f110: hist `P` / new `P` drawn=`None` reason=`中期保留功能牌, 优先出普通数字牌黄6, 同时照顾队友黄色` lacks=`{}` opening=`True`
- f187: hist `P` / new `D` drawn=`None` reason=`` lacks=`{}` opening=`False`
- f538: hist `DRAW_KEEP` / new `DRAW_PLAY` drawn=`黄6` reason=`抽到可出的数字牌黄6, 打出推进 (弹窗可出提示生效: 顶牌被遮挡/误读, 信任客户端可出态)` lacks=`{}` opening=`False`
- f565: hist `DRAW_KEEP` / new `DRAW_PLAY` drawn=`红4` reason=`抽到可出的数字牌红4, 打出推进` lacks=`{}` opening=`False`
- direction flips: [{'frame_idx': 356, 'event_id': 3, 'type': 'DIRECTION_FLIPPED', 'turn_seq': 1, 'from_dir': 'ccw', 'to_dir': 'cw', 'trigger_seat': 'self', 'via_reverse_or_active': 'reverse'}]
### 235122 (15 saved frames)
- f288: hist `P` / new `P` drawn=`None` reason=`下家(右)仅剩1张, 无攻击/缺色牌, 出异色同数字蓝9换色` lacks=`{}` opening=`False`
- direction flips: []
### 235350 (11 saved frames)
- f222: hist `C` / new `C` drawn=`None` reason=`手牌多数色绿` lacks=`{}` opening=`True`
- f270: hist `P` / new `P` drawn=`None` reason=`中期保留功能牌, 优先出普通数字牌黄9, 同时照顾队友黄色` lacks=`{}` opening=`True`
- direction flips: []
