# Houdini Python Toolkit (`chd_toolkits`)

`HOUDINI/scripts/python/chd_toolkits/` 是一個 Houdini 用的 Python package，整合：

- Houdini geometry 與 numpy 的橋接
- 影像 2D 卷積
- USD prim / material / clip / layer 查詢（含 USD↔Houdini matrix 轉換）
- COLMAP `points3D.bin` → Houdini 點雲
- Nerfstudio `transforms.json` → Houdini 動畫相機
- USD Value Clips stitcher（純 Python 函式介面，無 CLI）
- Afanasy job submission（Houdini 內的 PySide6 面板）
- USD layer inspector（盤點 stage 用到的所有 layer 與其 Houdini 存檔設定）

安裝設定請參考 [`HOUDINI/README.md`](../../README.md)。安裝完成後在 Houdini 的 Python shell / Python SOP / HDA event handler 即可：

```python
import chd_toolkits as ct

ct.compute_prim_scale(prim, frame)
ct.point_attrib_to_numpy(geo, "P")

from chd_toolkits.colmap_points import read_points3d_binary_to_geo
from chd_toolkits.nerfstudio_cam import create_animated_camera
from chd_toolkits.stitch_usd_clips import stitch_clips
from chd_toolkits.layer_inspector import LayerInspector
```

## 套件結構

```text
HOUDINI/scripts/python/
├── pyproject.toml             pytest 設定（非 packaged Python project）
├── chd_toolkits/
│   ├── __init__.py            re-export core helpers; defensive 對 plain Python（無 hou）
│   ├── core.py                Houdini / numpy / USD 核心 helper
│   ├── colmap_points.py       COLMAP .bin → Houdini geometry
│   ├── nerfstudio_cam.py      Nerfstudio transforms.json → Houdini 動畫相機
│   ├── afanasy_submitter.py   PySide6 面板 → Afanasy job submission
│   ├── layer_inspector.py     stage layer 盤點 + Houdini 存檔設定
│   └── stitch_usd_clips.py    USD Value Clips stitcher（純 Python 函式介面）
└── tests/
    ├── conftest.py            sys.path 補上 chd_toolkits 上層
    ├── run_hython.py          $HFS/bin/hython -m pytest tests/ 的 wrapper
    ├── test_afanasy_submitter.py   command / submission / 面板流程（mock）
    ├── test_stitch_usd_clips.py    pxr-only；hython 或 plain Python 皆可
    ├── test_layer_inspector.py     pxr-only；hython 或 plain Python 皆可
    ├── test_invokegraph_skinned.py husdplugins 的 invokegraph_skinned；hython only
    ├── test_portablereferences.py  husdplugins 的 portablereferences；hython only
    ├── test_core_usd.py            core 的 USD 函式；hython only
    └── test_core_numpy.py          core 的 numpy 函式；hython only
```

`__init__.py` 採 try/except 包裹 `from .core import ...`，所以在 plain Python（無 `hou`、有 `pxr`）下也能 `from chd_toolkits.stitch_usd_clips import stitch_clips` 而不會被 `core` 的 import 失敗連帶卡住。

## 相依

- `hou`（Houdini 內建）— core / colmap_points / nerfstudio_cam 需要
- `numpy` — core / colmap_points 需要
- `pxr.Usd` / `pxr.UsdGeom` / `pxr.UsdShade` / `pxr.Sdf` / `pxr.Gf` — core / stitch_usd_clips / layer_inspector 需要（Houdini 或 `pip install usd-core`）
- `scipy`（**可選**；若存在則自動暴露 `chd_toolkits.scipy_convolve2d`）
- `hou`、`PySide6` — afanasy_submitter 面板需要 Houdini 圖形介面環境
- `af`（CGRU/Afanasy）— 提交時需要能在 Houdini 內 `import af`，並已配置 Afanasy server 連線

## 測試

測試集中在 `tests/`，**主要設計在 Houdini 自帶的 hython 環境中跑** — 這樣 `pxr` 用的是 Houdini bundle 版而非 pip 的 `usd-core`，避免版本與 patch 差異導致「測試綠燈、實機壞」的情境。

### 在 hython 內跑（推薦）

1. 設好 `HFS` 指向 Houdini 安裝路徑：
   - Windows：`set HFS=C:\Program Files\Side Effects Software\Houdini 21.0.376`
   - Linux：`export HFS=/opt/hfs21.0.376`
2. 安裝 pytest 到 hython 的 Python（一次性）：
   ```shell
   "%HFS%\bin\hython" -m pip install pytest
   ```
3. 跑全部測試：
   ```shell
   python tests/run_hython.py
   ```
   或加 pytest 參數：
   ```shell
   python tests/run_hython.py -v -k stitch
   ```

`tests/run_hython.py` 會找 `$HFS/bin/hython`、定位 `pyproject.toml`、用 hython 執行 `pytest tests/`。

### 在 plain Python 跑（可選）

`test_stitch_usd_clips.py` 是純 pxr，可以離開 Houdini 在 plain Python 跑：

```shell
pip install pytest usd-core
cd HOUDINI/scripts/python
pytest tests/test_stitch_usd_clips.py
```

`test_afanasy_submitter.py` 使用標準函式庫 `unittest`，以假的 Houdini、Qt 與 Afanasy 介面測試流程，可在 plain Python 執行，無須安裝 PySide6 或連線到 farm：

```powershell
# 在 HOUDINI/scripts/python 下，替換成已確認的 Python 執行檔完整路徑。
& 'C:\path\to\python.exe' -m unittest discover -s tests -p test_afanasy_submitter.py -v
```

其餘需要 `hou` 的測試會在缺少它時自動 skip（透過 `pytest.importorskip`）。

### 測試覆蓋現況

| 檔案 | 覆蓋 | 環境 |
|---|---|---|
| `test_afanasy_submitter.py` | Base64 路徑、command 與 frame step、Windows 引號包裹與 8.3 短路徑解析、job/block 組裝、環境變數篩選注入（白名單與前綴比對含 HTOA／Arnold 與 `HOUDINI_OTLSCAN_PATH`、大小寫不敏感、敏感關鍵字與授權變數排除、Houdini 自行加入的 `HOUDINI_*` 不送、`PYTHONPATH` 不經 setEnv、改由命令前的 `set` 帶入 `FARM_PYTHON_PATHS`、setEnv graceful fallback、`needs_short_path_expansion()` 的 `*PATH` 後綴與例外名單判定、僅對路徑清單變數展開 8.3 短路徑且保留 `&`、非路徑變數不做展開、路徑轉正斜線、系統 `PATH` 不注入）、面板預設值、ROP 選取（含 File Cache／Vellum I/O 經內部子節點解析、usdrender_rop 的 Save to Directory 檢查與存檔前強制 Delete Files=Always、Use Selected ROP 停用 ROP Node 欄位）、Simulation 開關（強制單一 task、停用 Frames per task 欄位）、存檔確認取消、錯誤訊息與視窗替換 | hython / plain Python；UI 與 af 使用 mock |
| `test_stitch_usd_clips.py` | 全部公開函式 + integration（含巢狀 primpath 階層保留、distinct `clip_primpath`、`frame_range`/`scene_range` 反向拒絕） | hython / plain Python |
| `test_layer_inspector.py` | layer 列舉（含 sublayer / session layer、`include_session_layers=False` 的排除行為、已載入 vs 未載入 payload、value clip 不需先取樣）、`HoudiniSavePath` / `HoudiniSaveControl` 讀取（customLayerData 與 `/HoudiniLayerInfo` prim 兩種來源）、各 save control token 的 `willWriteFile` 判定、`creatorNode` / `isSopLayer` 欄位、`unresolved_sublayers`（含 reference layer 底下缺失 sublayer 的回歸測試）、`full_report` summary、`to_json` / `layers_to_json`、`Sdf.AssetPath` 的 JSON 轉換 | hython / plain Python |
| `test_invokegraph_skinned.py` | `husdplugins/houdiniprocedurals/invokegraph_skinned.py`：`--skin` flag 解析（含未知 flag 拒絕）、skinned 點位對照 `SkinningQuery` / `BlendShapeQuery` 獨立計算的結果（input 指向 mesh / Xform / SkelRoot / 上層 prim，整數幀與子幀）、blendshape 與 rigid 綁定、normal 跟隨蒙皮、排除未綁骨架的 prim、有骨架綁定但無 SkelRoot 時不產生 stage、算圖 stage（session 與 root layer）不被修改、`procedural()` 整合測試（同一份 inputs 混用 bind pose 與 `--skin`，invokegraph verb 以替身記錄輸入）、`procedural()` 回傳格式依 Houdini 版本切換（H21 單一 geometry、H22 時間樣本清單）、`--velocity`（skinned input 對照參考值、使用相機 shutter 或預設 ±0.25 格、無 `--skin` 的時間樣本 mesh、拓樸改變時跳過並警告） | hython only |
| `test_portablereferences.py` | `husdplugins/outputprocessors/portablereferences.py`：搜尋路徑、URI 與 expression 不改寫，輸出目錄內的檔案轉相對路徑，目錄外維持絕對路徑 | hython only |
| `test_core_usd.py` | `compute_prim_scale`、`get_material_from_prim`、`get_all_asset_paths_from_*`、`get_clip_*`、`get_all_layers_in_layer`（含 cycle detection、`report_missing`）、`get_all_asset_paths_from_stage` / `get_all_clip_sequences_from_stage`（relative `prim_path` 拒絕）、`get_all_shader_texture_paths_from_stage`（UDIM、missing、binding 無關、AssetArray input、time-sampled input）、`get_all_vdb_paths_from_stage`（time sample 聯集、default fallback、Field3DAsset 排除、missing）、`dump_json`、`set_prim_transform`（直接套用、replace_existing_local 逆矩陣抵消、recook 冪等性、型別支援、動態 timecode） | hython only |
| `test_core_numpy.py` | `convolve2d`（含 input validation、dtype 升格、kernel flip）、`scipy_convolve2d`（若 scipy 存在） | hython only |
| `test_core_hou.py` | `matrix_manipulate`（identity/translate/Matrix3 升格/shape 拒絕）、`primitive_xform`（identity/translate/int time wrap）、`point_attrib_to_numpy`（float/int 屬性、missing） | hython only |
| `test_colmap_points.py` | `read_points3d_binary_to_geo`（合成 COLMAP `.bin`、位置/色彩/error/track skip、`geo.clear()`、missing file、非 `.bin` 副檔名、截斷檔案 raise 且清空 geometry） | hython only |
| `test_nerfstudio_cam.py` | `create_animated_camera`（節點建立、custom subnet、focal length 計算、解析度、6 軌 keyframe、playbar range、缺檔/空 frames 回 None、destroy+rebuild） | hython only |

`conftest.py` 的 autouse fixture 在每個測試後自動 `hou.hipFile.clear()`，避免 `nerfstudio_cam` 建的 DAG / playbar 狀態污染下個測試。

`tests/conftest.py::MockSopNode` 是給 `colmap_points` 用的最小 `hou.SopNode` stub（只實作 `.geometry()`），避免測試要真的 cook Python SOP。

## API

### `afanasy_submitter` — Afanasy 提交面板

在 Houdini 的 Python Shell 或 Python Shelf Tool 中執行：

```python
from chd_toolkits import afanasy_submitter

afanasy_submitter.show()
```

`show()` 以 Houdini 主視窗為 parent 開啟 PySide6 面板並回傳 dialog；重複呼叫會關閉先前的面板。

#### 面板欄位

| 欄位 | 預設 | 用途 |
|---|---|---|
| Job Name | 目前 HIP 檔名（不含副檔名） | 面板顯示名稱；實際送出的 Afanasy job 名稱會是 `<Job Name> - <解析後的 ROP 完整路徑>` |
| Hython | 目前 Houdini 的 `$HFS/bin/hython.exe`（非 Windows 為 `hython`，Windows 上會自動解析 8.3 短路徑為完整長路徑） | Worker 執行檔路徑，可修改或 Browse |
| ROP Node | 空白 | 用 Browse 開啟 Houdini 節點選擇器 |
| Use Selected ROP | 未勾選 | 改用按下 Submit 當下的 Houdini 選取節點，取代 ROP Node 欄位；勾選後 ROP Node 欄位（含 Browse 按鈕）會在 UI 上停用 |
| Simulation | 未勾選 | 勾選後整個 Frame Start–End 範圍強制只送出**一個 task**（模擬結果幀與幀之間有依賴，不能拆成多個平行 task），同時 UI 上會停用 Frames per task 欄位 |
| Frame Start / End | 目前 playback range | 渲染起訖幀 |
| Frame Step | `1` | 幀增量，同時傳給 Afanasy 與 ROP |
| Frames per task | `1` | 每個 task 的幀數，交由 Afanasy numeric block 拆分；勾選 Simulation 時這個欄位會被停用且忽略 |
| Capacity | `800` | `block.setCapacity()` |
| Job Priority | `80` | `job.setPriority()` |

勾選 **Use Selected ROP** 時必須恰好選取一個節點，並通過 `resolve_rop_node()` 解析：`isinstance(node, hou.RopNode)` 的節點（含子類別）直接接受；非 ROP 節點若有下列其中一個內部子節點且該子節點是 ROP，會改用該子節點提交（皆已透過 hython 對照真實節點確認）：

- **File Cache**（`filecache::2.0`）：子節點 `render`，型別 `rop_geometry`
- **Vellum I/O**（`vellumio::2.0`）：內部包了一個 File Cache，所以巢狀多一層，子節點是 `filecache/render`

未選取、多選、或都不符合上述任何一種都會中止提交。

Browse 按鈕的節點選擇器仍然只列出 ROP context 節點（`node_type_filter=hou.nodeTypeFilter.Rop`），**不會**列出 File Cache／Vellum I/O 這類節點；要用它們提交，請在 Network Editor 裡選取該節點後改用 **Use Selected ROP**。

`usd_rop`／`usdrender_rop`（Solaris LOP context 的輸出節點）本身就是 `hou.RopNode` 的實例（已透過 hython 對照真實節點確認），不需要透過上述的內部子節點解析，直接走一般 ROP 那條路。

`usdrender_rop` 另外多一項檢查：只要它的「Save to Directory」output processor（`enableoutputprocessor_savetodirectory`）是開啟的，`savetodirectory_directory` 就不能維持預設值（`$HOUDINI_TEMP_DIR/usd_renders/$RENDERID`，每台機器的本機暫存目錄，farm 上其他機器找不到），而且必須設定在 `$HIP` 底下（以 `$HIP` 或 `${HIP}` 開頭）。不符合會中止提交並顯示錯誤訊息。若該 output processor 被關閉，則不檢查這個參數。

`usdrender_rop` 還會在**存檔前**自動把 `deletefiles`（Delete Files，字串型 menu parm，選項為 `intempdir`／`always`／`never`）設成 `always`（Always Delete，menu index 1，已透過 hython 對照真實節點確認）。這個設定一定要在 `hou.hipFile.save()` 之前完成，因為 farm worker 是從存檔後的場景檔渲染，不是即時記憶體中的節點狀態。

#### 提交流程

1. 按 Submit 後驗證欄位與 ROP。尚未命名的新 HIP 必須先 Save As；Frame Start 不得大於 End，Step、Frames per task 與 Capacity 必須為正數。
2. 顯示 **Save and Submit** 對話框與目前 HIP 路徑。按 **OK** 才呼叫 `hou.hipFile.save()`；按 **Cancel** 或關閉對話框就終止，不存檔、不提交。預設按鈕為 Cancel。
3. 儲存成功後，在 Houdini 內使用 `af` 建立一個 `af.Job`（名稱為 `<Job Name> - <解析後的 ROP 完整路徑>`，不是面板上單純輸入的 Job Name）和一個 service 為 `hbatch` 的 `af.Block`，設定 command、numeric frame range、capacity 與 priority。若該 block 提供且支援呼叫 `setEnv`，則將當前 session 中經過篩選的環境變數注入（包含精確名稱 `SIDEFXLABS`、`HOUDINI_PATH`、`HOUDINI_OTLSCAN_PATH`、`HOUDINI_CGRU_PATH`，以及符合前綴 `CGRU_*`、`RP_*`、`PUB_*`、`JOB_*`、`AXIOM_*`、`REZ_*`、`HTOA*`、`ARNOLD_*` 的變數；名稱比對不分大小寫，因為 Windows 的 `os.environ` 會將 key 轉成大寫；即使符合前綴，任何含有 `KEY`、`TOKEN`、`PASSWORD`、`PASS`、`SECRET`、`PASSWD`、`PWD`、`CREDENTIAL`、`AUTH`、`LICENSE` 等字眼的變數皆會嚴格排除，但 `KEYFRAME`、`AUTHOR`、`RENDER_PASS`、`PASS_NAME` 這幾個製作用語不算在內）。`HOUDINI_*` 刻意逐一列名而不用前綴：執行中的 Houdini 會自行在 process 環境加入 `HOUDINI_USER_PREF_DIR`、`HOUDINI_TEMP_DIR`、`HOUDINI_VERSION`、`HOUDINI_USD_DSO_PATH`、`HOUDINI_HQUEUE_SERVER` 等本機專屬的值，送到 worker 會蓋掉它自己的設定。另外 `RP_WORK_NODE_TYPE`、`RP_HOST_NAME`、`RP_HOST_DNS_NAME`、`RP_PILOTPDG_SESSION_ID` 雖符合 `RP_*` 前綴也不送：它們描述送出 job 的工作站本身，送到 farm 會讓算圖機以為自己是那台工作站（`RP_APP_INFO`、`RP_TMP_DPATH` 照常送出：pipeline 的啟動程式會讀取它們）。授權伺服器（`SOLIDANGLE_LICENSE`、`ARNOLD_LICENSE_*` 等）交給 farm 自行設定：自架授權的工作站其值為 `5053@localhost`，送到 worker 會指回 worker 自己。注入前會在 Windows 上把路徑清單變數值中的 8.3 短路徑（`C:\PROGRA~1\...`）展開為完整長路徑——HTOA 會以短路徑形式寫入 `HOUDINI_PATH` 與 `ARNOLD_MATERIALX_NODE_DEFINITIONS`，而 8.3 別名是各機器自行產生的，farm worker 上可能對應到不同目錄或因未啟用 8dot3name 而完全無效。哪些變數要展開由 `needs_short_path_expansion()` 判定：名稱以 `PATH` 結尾（不分大小寫，涵蓋 `PATH`、`PYTHONPATH`、`HOUDINI_PATH`、`HTOA_PATH`、`ARNOLD_PLUGIN_PATH` 等，未來新外掛的 `*_PATH` 自動適用），或列在 `SHORT_PATH_ENV_NAMES` 例外名單中（`ARNOLD_MATERIALX_NODE_DEFINITIONS`、`HTOA`、`HTOA_ROOT`、`SIDEFXLABS`：值是路徑但名稱不以 PATH 結尾）。不全面套用的原因是並非所有變數都是路徑，會有把「剛好含 `~` 又剛好對應到工作目錄下某檔案」的非路徑值誤改寫的風險；符合條件的變數也只有「含 `~` 且實際存在」的項目會被改寫（無法解析的路徑無從展開，維持原值），因此 Houdini 的 `&`（預設路徑）會原樣保留。展開後會再把反斜線統一轉成正斜線——`Path.resolve()` 回傳的是原生分隔符，不轉的話同一個值會混用兩種斜線，而 Houdini 本來就是以正斜線寫入 `HOUDINI_PATH` 的。系統 `PATH` **不會被注入**：`setEnv` 不會附加到 worker 的值，把工作站的 `PATH` 送過去可能會把 farm 配置在 worker 上的 `PATH` 整個蓋掉，包含 Arnold `ai.dll` 所在的目錄（Windows 靠 DLL 搜尋路徑找它），導致 worker 出現「找不到 ai.dll」。worker 的環境應由 farm 自行配置。`PYTHONPATH` 不經 `setEnv` 送出：worker 自己有定義同名變數時，結果取決於 Windows 上 afrender 的版本——2025-11-25 之前建置的（CGRU commit `82f6d2b4b` 之前）會保留 worker 的值，之後的會改用 job 送來的值。`HOUDINI_PATH` 等其他變數也受此影響。`PYTHONPATH` 需要兩邊的路徑都在，所以改為在 render 命令前加上 `set "PYTHONPATH=C:/RP_APP/show_pipe_infra_transition/common/python/3;%PYTHONPATH%" &&`（`FARM_PYTHON_PATHS`），在執行命令的 cmd.exe 內設定，`%PYTHONPATH%` 保留機器原本的路徑在後。工作站本身的 `PYTHONPATH` 不送。斜線轉換只在 Windows 上作用：反斜線在 POSIX 是合法檔名字元，所以在非 Windows 平台一律 no-op；若 block 不具備 `setEnv` 則略過注入並保持流程正常運作，最後呼叫 `job.send()`。
4. 顯示提交結果；驗證、存檔或送出失敗時顯示錯誤訊息。處理期間 Submit 暫時停用，結束或取消後恢復。

Worker 實際執行的是 `hython -c "..."`：解碼 HIP／ROP 路徑、載入 HIP、找到 ROP，再呼叫 `render(frame_range=(task_start, task_end, frame_step))`。HIP 與 ROP 路徑以 UTF-8 URL-safe Base64 嵌入 command；兩個 `@#@` 由 Afanasy 替換成 task 起訖幀。在 Windows 環境下，為防範 Afanasy 的 `cmd.exe /c` 執行器因引號剝除（quote stripping）機制將含空白的執行檔路徑截斷，指令外層會自動包裹雙引號保護（例如 `""C:\Program Files\...\hython.exe" -c "..." ""`）。

Worker 不需要安裝 `chd_toolkits`，也不需要共用臨時 Python 腳本；但必須能存取指定的 hython、HIP、場景資產及輸出路徑，並具備所需授權。工具沒有自動路徑映射，也不建立 HIP 快照，後續再儲存同一份 HIP 會影響尚未載入它的 tasks。

`submit_job()` 目前不會呼叫 `job.setNativeOS()` 限制 job 只跑在提交端的原生作業系統——這是刻意的假設：目前 render farm 全部是 Windows worker，尚無混合 OS 的情境。若未來 farm 加入非 Windows worker，需要補上 `setNativeOS()`（或依實際情境改用 `setAnyOS()`），否則命令列（`hython.exe`、路徑分隔符號等）在跨平台派送時會失敗。

上述確認對話框屬於面板流程；直接呼叫底層 `submit_job()` 會驗證、存檔並提交，不顯示確認視窗。自動化測試涵蓋 mock 流程，不代表已驗證真實面板顯示或 farm 渲染。

---

### `core` — Houdini / numpy / USD helpers

#### `matrix_manipulate`

```python
matrix_manipulate(
    matrix: Union[hou.Matrix3, hou.Matrix4],
    data: np.ndarray,
) -> Optional[np.ndarray]
```

用 Houdini 矩陣變換一組 row vector。內部把 `hou.Matrix3` 升為 `hou.Matrix4`，再以 homogeneous coordinate 做乘法。

- `matrix`：`hou.Matrix3` 或 `hou.Matrix4`。
- `data`：`np.ndarray`，shape 必須為 `(N, 3)`；不符合則回 `None`。
- 回傳：`np.ndarray`（`float32`，shape `(N, 3)`）；輸入 shape 不對時回 `None`。

#### `point_attrib_to_numpy`

```python
point_attrib_to_numpy(
    geo: hou.Geometry,
    attr: str = "P",
) -> Optional[np.ndarray]
```

把點屬性原始 buffer 直接 reinterpret 成 numpy array，不複製。

- `geo`：`hou.Geometry`。
- `attr`：`str`，點屬性名稱，預設 `"P"`。
- 回傳：`np.ndarray`，shape `(npoints, attr_size)`；int 屬性 dtype 為 `int32`、float 屬性為 `float32`。屬性不存在或非數值型別回 `None`。

#### `convolve2d`

```python
convolve2d(
    image: np.ndarray,
    kernel: np.ndarray,
    padding: int = 0,
    strides: int = 1,
    pad_mode: Optional[str] = None,
) -> np.ndarray
```

純 numpy 實作的 2D 卷積（會 flip kernel，行為與 `scipy_convolve2d` 一致）。簡單但慢，用於驗證或教學。

- `image`：2D `np.ndarray`；非 2D 丟 `ValueError`。
- `kernel`：2D `np.ndarray`；非 2D 丟 `ValueError`。
- `padding`：`int ≥ 0`，padding 量；負數或非整數丟 `ValueError`。
- `strides`：`int ≥ 1`，步長；小於 1 或非整數丟 `ValueError`。
- `pad_mode`：`Optional[str]`，傳給 `np.pad` 的 mode，預設 `None`（內部當 `"constant"`）。
- 回傳：`np.ndarray`，dtype 用 `np.result_type(image.dtype, kernel.dtype, np.float64)` 升格，shape `((H+2P-Kh)//strides + 1, (W+2P-Kw)//strides + 1)`。kernel 大於 padded image 時丟 `ValueError`。

#### `scipy_convolve2d`

```python
scipy_convolve2d(
    image: np.ndarray,
    kernel: np.ndarray,
    mode: str = "same",
    boundary: str = "symm",
) -> np.ndarray
```

`scipy.signal.convolve2d` 的薄封裝。**只有在 scipy 可 import 時才會被定義**（透過 `importlib.util.find_spec` 偵測），否則不會出現在 module 命名空間。

- `image`、`kernel`：2D `np.ndarray`。
- `mode`：`str`，`"full"` / `"valid"` / `"same"`，預設 `"same"`。
- `boundary`：`str`，`"fill"` / `"wrap"` / `"symm"`，預設 `"symm"`。
- 回傳：`np.ndarray`，shape 視 `mode` 而定。

#### `compute_prim_scale`

```python
compute_prim_scale(
    prim: Usd.Prim,
    time: Union[int, float, Usd.TimeCode] = Usd.TimeCode.Default(),
) -> Optional[List[float]]
```

世界空間 scale vector，內部用 `Gf.Matrix4d.Factor()` 做完整分解（不是 row length），能正確處理 shear 與非均勻 scale；mirror（矩陣 determinant < 0）一律只在 x 軸帶出負號，與實際鏡射哪一軸無關。

- `prim`：`Usd.Prim`；非 `Xformable` 回 `None`。
- `time`：`int` / `float` / `Usd.TimeCode`；非 `TimeCode` 會自動包成 `Usd.TimeCode(time)`。預設 `Usd.TimeCode.Default()`。
- 回傳：`List[float]`，三元素 `[sx, sy, sz]`；Factor 失敗或非 Xformable 回 `None`。

#### `primitive_xform`

```python
primitive_xform(
    prim: Usd.Prim,
    time: Union[int, float, Usd.TimeCode] = Usd.TimeCode.Default(),
) -> Optional[hou.Matrix4]
```

世界空間 transform 轉 `hou.Matrix4`。

- `prim`：`Usd.Prim`；非 `Xformable` 回 `None`。
- `time`：`int` / `float` / `Usd.TimeCode`，預設 `Usd.TimeCode.Default()`。
- 回傳：`hou.Matrix4`，由 `Gf.Matrix4d` 的四個 row 顯式構造；非 Xformable 回 `None`。

#### `set_prim_transform`

```python
set_prim_transform(
    prim: Union[Usd.Prim, UsdGeom.Xformable],
    matrix: Union[Gf.Matrix4d, hou.Matrix4, Sequence[float], np.ndarray],
    time: Union[int, float, Usd.TimeCode] = Usd.TimeCode.Default(),
    op_suffix: str = "sopTransform",
    replace_existing_local: bool = False,
) -> UsdGeom.XformOp
```

在 USD Prim 上設定 `xformOp:transform`，並將其 prepend 到 `xformOpOrder` 的最前端（index 0）。支援在 Houdini Python LOP / Inline Script 中快速套用 SOP 或外部矩陣。

- `prim`：`Usd.Prim` 或 `UsdGeom.Xformable`。
- `matrix`：支援 `Gf.Matrix4d`、`hou.Matrix4`、16-float Sequence（list/tuple）、4x4 巢狀序列或 numpy array。
- `time`：`int` / `float` / `Usd.TimeCode`，預設 `Usd.TimeCode.Default()`。若為動態變換可傳入當前 frame（如 `hou.frame()`）。
- `op_suffix`：`xformOp:transform` 的 suffix，預設 `"sopTransform"`。若已存在同名 op 則重複使用，避免每次 cook 重複堆疊 op。
- `replace_existing_local`：`bool`，預設 `False`。
  - `False`：直接將目標矩陣寫入該 op（作為 local pre-transform）。
  - `True`：排除該 op 自身，計算 Prim 上原有其他 xformOps 的 local transform 並取逆矩陣抵消，使最終的 local transformation 剛好等於 `matrix`。
- 回傳：`UsdGeom.XformOp`，已建立或更新的 transform op。

#### `get_material_from_prim`

```python
get_material_from_prim(prim: Usd.Prim) -> Optional[UsdShade.Material]
```

透過 `UsdShade.MaterialBindingAPI.GetDirectBinding` 取得直接綁定的 material。

- `prim`：`Usd.Prim`。
- 回傳：`UsdShade.Material`；無 direct binding（`GetMaterialPath().IsEmpty()`）或 material prim invalid 時回 `None`。

#### `get_all_asset_paths_from_prim`

```python
get_all_asset_paths_from_prim(prim: Usd.Prim) -> List[str]
```

收集 prim 上所有 `Sdf.ValueTypeNames.Asset` / `AssetArray` 型屬性的已解析路徑，含 timesamples，去重。空字串路徑（resolve 失敗）會被略過。

#### `get_clip_names`

```python
get_clip_names(prim: Usd.Prim) -> Optional[List[str]]
```

列出 prim 上 `clips` metadata 內所有 clipSet 名稱。無 `clips` metadata 時回 `None`。

#### `get_clip_sequences_from_prim`

```python
get_clip_sequences_from_prim(
    prim: Usd.Prim,
    clip: str = 'default',
) -> Optional[List[str]]
```

取指定 clipSet 的 `assetPaths` 已解析路徑（去重）。**template 形式的 clip（用 `templateAssetPath` 而非 `assetPaths`）會回 `None`**。

#### `get_all_clip_sequences_from_prim`

```python
get_all_clip_sequences_from_prim(prim: Usd.Prim) -> Optional[List[str]]
```

對 prim 上**所有** clipSet 做 `assetPaths` union；無 `clips` metadata 回 `None`。

#### `get_all_asset_paths_from_stage`

```python
get_all_asset_paths_from_stage(
    stage: Usd.Stage,
    prim_path: Union[str, Sdf.Path] = '/',
) -> List[str]
```

從 `prim_path` 開始用 `Usd.PrimRange` traverse，對每個 prim 呼叫 `get_all_asset_paths_from_prim` 並 union。instance 內的 prim 也會走訪，每個 prototype 只走一次；其他 `*_from_stage` 函式相同。`prim_path` 必須是絕對路徑（`Sdf.Path(prim_path).IsAbsolutePath()`），否則 `raise ValueError`——`Usd.Stage.GetPrimAtPath` 對相對路徑會回傳 invalid prim 而不是報錯，若不擋下來會靜默回傳空 list。

#### `get_all_clip_sequences_from_stage`

```python
get_all_clip_sequences_from_stage(
    stage: Usd.Stage,
    prim_path: Union[str, Sdf.Path] = '/',
) -> List[str]
```

從 `prim_path` 開始 traverse stage，對每個有 `clips` metadata 的 prim 呼叫 `get_all_clip_sequences_from_prim` 並 union。`prim_path` 必須是絕對路徑（`Sdf.Path(prim_path).IsAbsolutePath()`），否則 `raise ValueError`——`Usd.Stage.GetPrimAtPath` 對相對路徑會回傳 invalid prim 而不是報錯，若不擋下來會靜默回傳空 list。

#### `get_all_layers_in_layer`

```python
get_all_layers_in_layer(
    usd_layer: Union[str, Sdf.Layer],
    report_missing: bool = False,
) -> Union[List[str], Tuple[List[str], List[str]]]
```

走訪 layer 的所有 composition asset dependencies（sublayer / reference / payload，用 `Sdf.Layer.GetCompositionAssetDependencies`）並遞迴展開。Cycle detection key 用 `layer.realPath`（fallback `identifier`）統一比對，避免 root 用相對路徑開啟時繞過檢查。`` `"${VAR}/..."` `` 形式的路徑會用 layer 的 `expressionVariables` 展開後再開啟。主 layer 開不起來時回空 list（`report_missing=True` 時回 `([], [])`）。

`report_missing=True` 時回傳 `(found, missing)` tuple：`missing` 是打不開的依賴路徑（壞掉的 reference、被刪除的檔案等）；這些路徑仍然會出現在 `found` 裡（因為確實有被引用到），只是不會再往下遞迴展開。預設 `report_missing=False` 行為完全不變，只回傳 `found`。

#### `get_all_shader_texture_paths_from_stage`

```python
get_all_shader_texture_paths_from_stage(
    stage: Usd.Stage,
    prim_path: Union[str, Sdf.Path] = '/',
    report_missing: bool = False,
) -> Union[List[str], Tuple[List[str], List[str]]]
```

走訪 `prim_path` 底下所有 `UsdShade.Shader` prim（不論有沒有被 material binding 綁定），收集每個 shader input 裡型別是 `Asset` / `AssetArray` 的值（不篩參數名稱，非 `inputs:file` 的自訂 shader 參數也抓得到）。`prim_path` 必須是絕對路徑，否則 `raise ValueError`（同 `get_all_clip_sequences_from_stage`）。

**UDIM**：路徑帶 `<UDIM>` token（例如 `diffuse.<UDIM>.exr`）時，因為 resolver 不會展開 token，`resolvedPath` 一定是空的；這種路徑會被辨識出來、以原始 template 字串回傳，不會被濾掉也不會被誤判成 `missing`。不做 tile 展開（不會去 glob `1001`/`1002`... 等實際檔案）。

`report_missing=True` 時回傳 `(found, missing)`：`missing` 是解析失敗、且不是 UDIM template 的原始 asset path。跟 `get_all_layers_in_layer` 不同的是，這裡的 `missing` 路徑**不會**同時出現在 `found` 裡（沒有 UDIM 的不可解析貼圖路徑沒有意義上的「找到」）。

#### `get_all_vdb_paths_from_stage`

```python
get_all_vdb_paths_from_stage(
    stage: Usd.Stage,
    prim_path: Union[str, Sdf.Path] = '/',
    report_missing: bool = False,
) -> Union[List[str], Tuple[List[str], List[str]]]
```

走訪 `prim_path` 底下所有 `UsdVol.OpenVDBAsset` prim，讀取 `filePath` 屬性。只認 `OpenVDBAsset`，不含 `UsdVol.Field3DAsset`（`.f3d` 格式，跟 `.vdb` 無關，儘管共用 `UsdVol.FieldAsset` base schema）。`prim_path` 必須是絕對路徑，否則 `raise ValueError`（同 `get_all_clip_sequences_from_stage` / `get_all_shader_texture_paths_from_stage`）。

**Time sample**：VDB 序列幾乎都是用 time sample 存每一幀不同的實際檔名（例如 `sim.0001.vdb`、`sim.0002.vdb`），不是單一 default 值，所以會遍歷 `attr.GetTimeSamples()` 全部時間點並聯集；沒有 time sample 時才 fallback 讀 default 值。不做 UDIM 判斷（VDB 檔名不會有 `<UDIM>` 這種 2D 貼圖 tiling token）。

`report_missing=True` 時回傳 `(found, missing)`：解析失敗的路徑只會出現在 `missing`，不會同時出現在 `found`（跟 `get_all_shader_texture_paths_from_stage` 同樣的 found/missing 不重疊語意，跟 `get_all_layers_in_layer` 不同）。

#### `dump_json`

```python
dump_json(data, path: Union[str, Path, None] = None) -> Optional[str]
```

把 `data`（例如上面幾個函式回傳的 list / tuple / dict）序列化成 JSON。不給 `path` 就回傳 JSON 字串；給 `path` 就直接寫檔（UTF-8）並回傳 `None`。不依賴 `hou` / `pxr`，純 `json` + `pathlib`。

```python
dump_json(get_all_layers_in_layer(layer), "deps.json")

found, missing = get_all_layers_in_layer(layer, report_missing=True)
dump_json({"found": found, "missing": missing}, "deps.json")
```

---

### `colmap_points` — COLMAP `.bin` → Houdini geometry

#### `read_points3d_binary_to_geo`

```python
read_points3d_binary_to_geo(
    path_to_model_file: str,
    parent_node: hou.SopNode,
) -> Optional[int]
```

讀 COLMAP `points3D.bin` 寫入 Python SOP 的 geometry，建立 `P`、`Cd`（0–1 normalize）與 `error` 屬性，含 `InterruptableOperation` 進度條。

- `path_to_model_file`：`points3D.bin` 路徑。非 `.bin` 副檔名或檔案不存在會跳訊息並回 `None`。
- `parent_node`：Python SOP，其 `geometry()` 是接收點雲的容器。
- 回傳：實際寫入的點數；檔案缺失或副檔名不符回 `None`。
- 檔案內容被截斷（header 宣告的點數比實際能讀到的多）會 `raise ValueError` 並清空 geometry，不會回傳部分成功的點數。

座標系統保持 COLMAP 原樣（Z-up）；要在 Houdini Y-up 顯示自行接 Transform SOP。

#### 使用方式

在 Python SOP 內：

```python
from chd_toolkits.colmap_points import read_points3d_binary_to_geo
node = hou.pwd()
read_points3d_binary_to_geo("/path/to/points3D.bin", node)
```

---

### `nerfstudio_cam` — Nerfstudio `transforms.json` → 動畫相機

#### `create_animated_camera`

```python
create_animated_camera(
    json_path: str,
    global_scale: float = 1.0,
    cam_name: str = "Nerfstudio_Animated_Cam",
    aperture_width: float = 36.0,
    subnet_name: str = "NeRF_Import",
) -> Optional[hou.ObjNode]
```

讀 Nerfstudio `transforms.json`，在 `/obj/<subnet_name>` 下建立一台 keyframed 相機，每個 JSON frame → 一組 tx/ty/tz/rx/ry/rz keyframe，套 `linear()`。影格編號取 `file_path` 檔名中的最後一組數字（`cam01_0005.png` → 5）。旋轉值會選最接近前一格的等價角度，避免 subframe 翻轉。

- `json_path`：Nerfstudio JSON 路徑。
- `global_scale`：translation 縮放倍率。
- `cam_name`：相機節點名（已存在會 destroy 再重建）。
- `aperture_width`：底片寬度 (mm)，與 JSON 的 `fl_x`、`w`（沒有 `fl_x` 時用 `camera_angle_x`）一起算 focal length (mm)。個別 frame 有自己的內參時優先採用；各 frame 的 focal length 不同時會加上 `focal` 的 keyframe，解析度則取第一個 frame 的。
- `subnet_name`：容納相機的 subnet，無則建立。
- 回傳：建立的 `hou.ObjNode`；檔案不存在或無 frame 時回 `None`。

執行後會把 playbar 範圍設成首末 frame，並 set current frame 到起始 frame。座標系統校正目前是 identity（`hou.hmath.buildRotate(0, 0, 0)`），預留 hook，需要再自行接 Transform。

---

### `stitch_usd_clips` — USD Value Clips stitcher

把逐 frame 的 USD cache 串成單一 stage 的 USD Value Clips 形式，含 manifest / topology 自動產出。`upAxis` 與 `metersPerUnit` 沿用 probe frame。

#### `stitch_clips`

```python
stitch_clips(
    filepath_template: str,
    primpath: str,
    output_path: str,
    frame_range: tuple[int, int],
    scene_range: tuple[int, int] | None = None,
    loop: bool = False,
    clip_set: str = "default",
    clip_primpath: str | None = None,
    strict: bool = False,
    gen_topology: bool = True,
    gen_manifest: bool = True,
    probe_frame: int | None = None,
    auto_detect_prim: bool = True,
    fps: float | None = None,
) -> None
```

支援的 frame token：

- Python `.format` 風格：`/cache/sim.{frame:04d}.usd`
- Houdini `$F` 風格：`/cache/sim.$F4.usd`

主要參數：

| 參數 | 預設 | 用途 |
|---|---|---|
| `filepath_template` | (必填) | 逐 frame 路徑樣板，支援 `{frame:04d}` 或 `$F4`；相對路徑以目前工作目錄為準，寫入時轉成絕對路徑 |
| `primpath` | (必填) | 套用 clips 的 stage prim path |
| `output_path` | (必填) | 輸出 `.usd` / `.usda` / `.usdc` |
| `frame_range` | (必填) | 原始檔案 frame 範圍 `(start, end)`（含尾） |
| `scene_range` | `None` | 場景時間軸範圍；`None` 等於 `frame_range` |
| `loop` | `False` | scene_range 比 frame_range 長時迴圈延伸 |
| `clip_set` | `"default"` | clip set 名稱 |
| `clip_primpath` | `None` | clip 檔案內的 prim 路徑；`None` 等於 `primpath`。必須直接寫在 clip 檔裡：來自 instance、reference 或 sublayer 的 prim，value clip 讀不到，會拋出 `ValueError` |
| `strict` | `False` | 任一 frame 檔案缺失即 raise `FileNotFoundError` |
| `gen_topology` / `gen_manifest` | `True` | 是否自動產生 topology / manifest |
| `probe_frame` | `None` | 生成 topology / manifest 的 frame；`None` 用 `frame_range` 起點 |
| `auto_detect_prim` | `True` | 列出 probe frame 中有動畫的 prim 供檢查；不影響輸出，clips 一律掛在 `primpath` 並涵蓋其下所有 prim |
| `fps` | `None` | 輸出 stage 的 FPS；`None` 自動從 probe frame 偵測 |

失敗條件：
- `frame_range` 或 `scene_range` 的 end < start → `ValueError`
- `probe_frame` 不在 `frame_range` 內 → `ValueError`
- `probe_frame` 對應檔案不存在 → `FileNotFoundError`
- `strict=True` 且任一 frame 檔案缺失 → `FileNotFoundError`
- 無法在 stage 上 define `primpath` → `RuntimeError`

#### 使用範例

```python
from chd_toolkits.stitch_usd_clips import stitch_clips

stitch_clips(
    filepath_template="/cache/sim.{frame:04d}.usd",
    primpath="/World/Geo/sim",
    output_path="/cache/stitched.usd",
    frame_range=(1, 50),
)
```

#### 輔助函式

`stitch_usd_clips` 也對外暴露幾個可獨立使用的工具：

- `resolve_filepath(template, frame)` — 解析 `{frame:04d}` / `$F` 樣板
- `build_clip_frame_lists(frame_range, scene_range, loop)` — 計算 scene/file frame 對應 list
- `validate_files(filepaths, strict=False)` — 檢查檔案存在
- `find_all_animated_prims(probe_frame_path, root_primpath)` — 走訪 probe frame 找出有 timesample 的 prim
- `generate_topology(probe_frame_path, clip_primpath, topology_path)` — 產生 topology layer
- `generate_manifest(probe_frame_path, clip_primpath, manifest_path)` — 產生 manifest layer

### `layer_inspector` — USD layer 盤點

盤點一個 `Usd.Stage` 用到的所有 layer，並讀出每個 layer 的 Houdini 存檔設定，用來確認「這次存檔到底會寫出哪些檔案、是被哪些 LOP 節點編輯的」。

#### `LayerInspector`

```python
LayerInspector(
    stage: Usd.Stage,
    include_refs: bool = True,
    include_session_layers: bool = True,
    resolve_nodes: bool = True,
)
```

| 參數 | 預設 | 用途 |
|---|---|---|
| `stage` | (必填) | 要盤點的 `Usd.Stage`（例如 `lop_node.stage()`） |
| `include_refs` | `True` | 除了 layer stack，也納入 composition 實際走訪到的 layer（reference / 已載入的 payload / value clip） |
| `include_session_layers` | `True` | 是否納入 session layer 及其底下的 sublayer |
| `resolve_nodes` | `True` | 把 `HoudiniEditorNodes` 的 session id 還原成節點路徑（需要 `hou`） |

`include_session_layers=False` 在 Houdini 內特別有用：`/stage` 的 session layer 底下掛著 Viewport State、Solo Lights／Geometry、Purpose、Selectability 等一整組 viewport 用的 sublayer，關掉之後只會留下真正的內容 layer（實測一個簡單場景是 14 → 5），`pendingWrites` 不受影響。

主要方法：

- `layers()` — 回傳所有 `Sdf.Layer`（含 session layer）。`include_refs=True` 時的範圍是 `GetUsedLayers()`，也就是 **composition 實際消費到的 layer**，而非「宣告過的所有依賴」：宣告了但未載入的 payload（`Usd.Stage.LoadNone` 或未 load 的 prim）不會出現在結果中——它不貢獻任何 opinion，存檔時也不會寫出任何東西。value clip 則不需要先讀取 attribute 就會出現（已實測確認）。
- `describe(layer, index=-1)` — 單一 layer 的完整描述 dict
- `report()` — 所有 layer 的描述 list
- `unresolved_sublayers()` — 宣告了但解不開的 sublayer（通常是檔案不存在）；掃描範圍與 `layers()` 一致，所以 reference / payload / clip 帶進來的 layer 也會被檢查
- `full_report()` — `report()` + `unresolvedSublayers` + `summary`
- `to_json(indent=2)` — `full_report()` 的 JSON 字串

`describe()` 的欄位：

| 欄位 | 說明 |
|---|---|
| `identifier` / `displayName` / `realPath` | layer 識別資訊；匿名 layer 的 `realPath` 為空字串 |
| `creatorNode` | 建立此 layer 的節點路徑（由 `HoudiniCreatorNode` 還原）。implicit layer 沒有 savePath、`displayName` 也只是 `'LOP'`，這個欄位是辨識它的唯一依據——Houdini 自己的 Scene Graph Layers 面板同樣用它當標籤 |
| `isSopLayer` | 是否為 SOP 匯入產生的 layer（`HoudiniTreatAsSopLayer`） |
| `implicit` | 是否為匿名（記憶體內、尚未對應檔案）layer |
| `savePath` / `saveControl` | `/HoudiniLayerInfo` 上的 `HoudiniSavePath` / `HoudiniSaveControl` |
| `willWriteFile` | 有 `savePath` 且 `saveControl` 屬於會寫檔的 token |
| `isRootLayer` / `isSessionLayer` / `dirty` / `muted` | layer 在 stage 中的角色與狀態 |
| `editorNodes` / `staleEditorNodeIds` | 編輯過此 layer 的 LOP 節點路徑；查不到的 session id 另外列出 |
| `customLayerData` | 全部 custom data，已轉成 JSON-safe 型別 |

`HoudiniSaveControl` 的 token（對照 Houdini 自身的 Scene Graph Layers 面板實作）：

| token | 會寫檔 | 面板顯示 |
|---|---|---|
| `Explicit` | 是 | 寫到 `HoudiniSavePath` |
| `IsFileFromDisk` | 是 | Replace File（覆寫來源檔） |
| `Placeholder` | 否 | Ignore |
| `DoNotSave` | 否 | Do Not Save |
| （沒有這個 key） | 否 | Implicit（併入 parent layer 一起存） |

Implicit layer（沒有 `HoudiniSaveControl` 的那些）在報告中 `savePath` / `saveControl` 都是 `None`、`displayName` 只會是 `'LOP'`，要辨識它們請看 `creatorNode` 與 `editorNodes`。

#### 使用範例

```python
from chd_toolkits.layer_inspector import LayerInspector

inspector = LayerInspector(hou.node("/stage/configurelayer1").stage())
report = inspector.full_report()

print(report["summary"]["pendingWrites"])   # 這次存檔會寫出的路徑
print(inspector.to_json())
```

模組層另有 `layers_to_json(stage, indent=2, **kwargs)`，等同 `LayerInspector(stage, **kwargs).to_json(indent)`。

`hou` 只在還原 `HoudiniEditorNodes` 時需要；`resolve_nodes=False`（或不在 Houdini 內）時只需 `pxr`。

## 設計筆記

- **命名**：全部 snake_case，與 Python 慣例一致。
- **回傳型別**：`Optional[List[...]]` 用於「資源不存在」回 None 的查詢；恆定回 list 的函式直接標 `List[...]`。
- **時間參數**：`core` 的 `compute_prim_scale` / `primitive_xform` 接受 `int`、`float` 或 `Usd.TimeCode`；非 TimeCode 會自動包成 `Usd.TimeCode(time)`。
- **mirror 偵測**：`compute_prim_scale` 用矩陣 determinant < 0 判定鏡像，慣例上在 x 軸帶出負號。
- **cycle detection**：`get_all_layers_in_layer` 用 visited set 追蹤 `layer.realPath` / 絕對路徑，避免 sublayer 互相 reference 造成無窮遞迴。
- **scipy 是 optional**：透過 `importlib.util.find_spec` 偵測；不存在時 `scipy_convolve2d` 不會被定義（不是 stub），呼叫端會看到 `AttributeError` 而非靜默走錯路徑。
- **無 Houdini 的場景**：`__init__.py` 對 `from .core import ...` 加 try/except，純 Python（無 `hou`、有 `pxr`）也能 `from chd_toolkits.stitch_usd_clips import stitch_clips` 當函式用。

## 參考文件

- HOM Geometry：<https://www.sidefx.com/docs/houdini/hom/hou/Geometry.html>
- HOM Matrix4：<https://www.sidefx.com/docs/houdini/hom/hou/Matrix4.html>
- HOM InterruptableOperation：<https://www.sidefx.com/docs/houdini/hom/hou/InterruptableOperation.html>
- Gf.Matrix4d：<https://openusd.org/release/api/class_gf_matrix4d.html>
- UsdGeomXformable：<https://openusd.org/release/api/class_usd_geom_xformable.html>
- UsdShade MaterialBindingAPI：<https://openusd.org/release/api/class_usd_shade_material_binding_a_p_i.html>
- USD Value Clips：<https://openusd.org/release/api/_usd__page__value_clips.html>
- Sdf.Layer：<https://openusd.org/release/api/class_sdf_layer.html>
- COLMAP Output Format：<https://colmap.github.io/format.html>
- Nerfstudio `transforms.json`：<https://docs.nerf.studio/quickstart/data_conventions.html>
