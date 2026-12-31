# OpenColorIO RV Setup

`RV/Python/rv_ocio_setup.py` 是一個供 OpenColorIO（OCIO）與 RV 播放器整合的自訂設定腳本，負責在載入素材時自動配置色彩管線節點。

## 功能特性

1. **自動識別與配置色彩節點**：
   - **`RVDisplayPipelineGroup`**：自動建立 `OCIODisplay`，並從支援的 View 清單中優先選取標準 ACES 顯示檢視（優先順序：`ACES 2.0 - SDR 100 nits (Rec.709)` > `ACES 1.0 - SDR Video`）。
   - **`RVLinearizePipelineGroup`**：自動建立 `OCIOFile`。先從檔名解析色彩空間。解析不到時，EXR 與 HDR 使用 `ACEScg`（config 沒有時改用 OCIO 的 `ROLE_SCENE_LINEAR`）；jpg、png、mov 等其他格式使用 config 的 file rules，config 設了 `strictparsing: false` 也一樣。第 1 版 config 沒有 file rules，這些格式維持 RV 原本的 pipeline。
   - **`RVLookPipelineGroup`**：如有指定的 look 設定則自動套用 `OCIOLook`。

2. **設定檔來源**：
   - 優先讀取環境變數 `$OCIO`。
   - 若未設定則讀取 RV 設定檔中的 `ocio_source_setup / ocio_config`。

## 安裝方式

將 `rv_ocio_setup.py` 放置於 RV 的 Python 搜尋路徑中，例如：

- Windows：`%APPDATA%/RV/Python/rv_ocio_setup.py`
- Linux / macOS：`~/.rv/Python/rv_ocio_setup.py`
