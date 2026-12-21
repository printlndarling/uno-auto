# Track A v1 training summary

- Device: `NVIDIA GeForce RTX 5060 Laptop GPU` / torch `2.14.1+cu130` / CUDA `13.0`
- Dataset: hand train 860 / val 386; top train real 253 + synthetic 2600; top val real 83 + synthetic 326
- Frozen gold SHA256 unchanged: `True`

## hand_slot_cls
- best epoch: 10 / 16; train time: 50.14 s; peak VRAM alloc/reserved: 1561.2 / 2228.0 MB
- val joint=0.9482 color=0.9948 symbol=0.9482 val_loss=1.04314 score=0.942358

## top_card_cls
- best epoch: 12 / 14; train time: 192.48 s; peak VRAM alloc/reserved: 2137.1 / 3058.0 MB
- val joint=0.7457 color=0.978 symbol=0.7457 val_loss=1.36936 score=0.77399
- val 6/9 exact=0.84 (n=50); unknown recall=0.9868 FP=8

## ONNX export
```json
{
  "hand_slot_cls": {
    "path": "runs/track_a_v1_train_20261218/export/hand_slot_cls.onnx",
    "bytes": 8652980,
    "opset": 17,
    "ort_providers": [
      "TensorrtExecutionProvider",
      "CUDAExecutionProvider",
      "CPUExecutionProvider"
    ],
    "verified_batch3_shapes": [
      [
        3,
        6
      ],
      [
        3,
        16
      ]
    ]
  },
  "top_card_cls": {
    "path": "runs/track_a_v1_train_20261218/export/top_card_cls.onnx",
    "bytes": 8652981,
    "opset": 17,
    "ort_providers": [
      "TensorrtExecutionProvider",
      "CUDAExecutionProvider",
      "CPUExecutionProvider"
    ],
    "verified_batch3_shapes": [
      [
        3,
        6
      ],
      [
        3,
        16
      ]
    ]
  }
}
```
