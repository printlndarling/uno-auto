# 大文件资产（模型权重与数据集）

Git 仓库不直接承载超过 100MB 的文件及数 GB 级数据集。以下资产随 GitHub Release 发布：

- Release: https://github.com/printlndarling/uno-auto/releases/tag/v1.0-assets

| Asset | 大小 | SHA256 |
| :--- | ---: | :--- |
| `Qwen3VL-4B-Instruct-Q4_K_M.gguf.part-00` | 1,572,864,000 B | `fe59cbda837a53105af6e0f5cde2ed697fe1a264df6a9eaf5ef66d1b2e552e59` |
| `Qwen3VL-4B-Instruct-Q4_K_M.gguf.part-01` | 924,417,664 B | `0487c2746ec50ade774c1e407252ae82aed461653905c1b6b94a8f61367eb04e` |
| `mmproj-Qwen3VL-4B-Instruct-F16.gguf` | 836,180,256 B | `256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331` |
| `data_datasets.tar.gz` | 1,260,007,443 B | `a3b3bb8c2f71ba62363c236f0e65f20360f341e665eff2737c5c9f0c0a4cfdfc` |
| `runs_train_datasets.tar.gz` | 1,713,101,825 B | `b8b108658d386f48af4aeb7b22a6b9eccab59923bdd6626f86f80fdbfc0070d2` |

`data_datasets.tar.gz` 包含 `data/captures_track_a_v1/`、`data/overlays/`、`data/screenshots/`；
`runs_train_datasets.tar.gz` 包含 `runs/track_a_v{1,2,3}_train_20261218/` 下的 `dataset/`、`yolo_dataset/`。
训练产出的 `.pt` / `.onnx` 权重与训练摘要 JSON 已直接提交在本仓库 `runs/` 下。

## 恢复

在仓库根目录下载 Release 资产后执行：

```bash
sha256sum -c SHA256SUMS
cat Qwen3VL-4B-Instruct-Q4_K_M.gguf.part-* > models/Qwen3VL-4B-Instruct-Q4_K_M.gguf
cp mmproj-Qwen3VL-4B-Instruct-F16.gguf models/
tar -xzf data_datasets.tar.gz
tar -xzf runs_train_datasets.tar.gz
```

下载方式示例：

```bash
gh release download v1.0-assets --repo printlndarling/uno-auto
```
